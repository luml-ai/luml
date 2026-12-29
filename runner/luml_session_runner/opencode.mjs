import { execFile } from "node:child_process"
import { randomUUID } from "node:crypto"
import { appendFileSync, constants, readFileSync, renameSync, writeFileSync } from "node:fs"
import { dirname, join } from "node:path"
import { promisify } from "node:util"

const folder = dirname(process.env.HOME)
const execute = promisify(execFile)
export const file = name => join(folder, name)

export function publish(name, text) {
  const temp = file(randomUUID())
  writeFileSync(temp, text, { flag: "wx", mode: 0o600 })
  renameSync(temp, file(name))
}

function log(text) {
  appendFileSync(file("events"), text + "\n", {
    flag: constants.O_APPEND | constants.O_WRONLY | constants.O_NOFOLLOW,
  })
}

async function server({ client }, { command }) {
  const [python, ...args] = command
  async function hook(action, data = null) {
    try {
      const job = execute(python, [...args, action, folder], { maxBuffer: Infinity })
      job.child.stdin.end(JSON.stringify(data))
      const { stdout } = await job
      return JSON.parse(stdout)
    } catch {
      publish("failure", "OpenCode hook failed")
      // Hold the tool result until the runner stops the failed session.
      return new Promise(() => {})
    }
  }

  let feedback
  const current = id => id && id === readFileSync(file("thread"), "utf8")
  publish("hooks-ready", "")
  return {
    "chat.message": async ({ sessionID }, { parts }) => {
      if (!current(sessionID)) return
      for (const part of parts) {
        if (part.type !== "text") continue
        // The folder reader already logged the board's feedback.
        if (part.text === feedback) feedback = undefined
        else part.text = await hook("prompt", part.text)
      }
    },
    "tool.execute.before": async ({ tool }, { args }) => {
      const filtered = await hook("before", { tool, args })
      if (filtered) args.command = filtered
    },
    "tool.execute.after": async ({ sessionID, tool }, result) => {
      const action = tool === "bash" ? "after-shell" : "after"
      Object.assign(result, await hook(current(sessionID) ? action : "mask", result))
    },
    "experimental.chat.messages.transform": async (_, { messages }) => {
      // A tool that throws never reaches tool.execute.after.
      const failed = messages.flatMap(message => message.parts)
        .filter(part => part.type === "tool" && part.state.status === "error")
      if (!failed.length) return
      const states = await hook("mask", failed.map(part => part.state))
      failed.forEach((part, index) => { part.state = states[index] })
      const last = failed.at(-1)
      if (messages.at(-1).parts.includes(last) && current(last.sessionID)) {
        const context = await hook("context")
        if (context) last.state.error += "\n" + context
      }
    },
    "experimental.chat.system.transform": async (_, { system }) => {
      Object.assign(system, await hook("mask", system))
    },
    "experimental.text.complete": async (_, { text }) => log(text),
    event: async ({ event: { type, properties } }) => {
      if (type === "message.part.updated") {
        const part = properties.part
        if (part.type === "tool" && part.state.status === "error") log(part.state.error)
        return
      }
      if (type !== "session.idle" && type !== "session.error") return
      const id = properties.sessionID
      if (!current(id)) return
      if (type === "session.error") {
        publish("failure", properties.error?.data?.message || "OpenCode request failed")
        return
      }
      try {
        feedback = await hook("idle")
        await client.session.promptAsync({
          path: { id },
          body: { parts: [{ type: "text", text: feedback }] },
          throwOnError: true,
        })
      } catch {
        publish("failure", "OpenCode could not continue the conversation")
      }
    },
  }
}

export default { id: "prisma", server }
