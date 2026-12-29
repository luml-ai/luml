import { existsSync, readFileSync } from "node:fs"
import { setTimeout as sleep } from "node:timers/promises"
import { file, publish } from "./opencode.mjs"

export default {
  id: "prisma",
  async tui(api) {
    // Only submit the task once the filtering hooks and the native UI are both live.
    while (!api.state.ready || !existsSync(file("hooks-ready"))) await sleep(20)
    try {
      let sessionID
      if (existsSync(file("thread"))) {
        sessionID = readFileSync(file("thread"), "utf8")
      } else {
        const { data } = await api.client.session.create({}, { throwOnError: true })
        sessionID = data.id
        publish("thread", sessionID)
      }
      api.route.navigate("session", { sessionID })
      const text = readFileSync(file("prompt"), "utf8")
      await api.client.session.promptAsync(
        { sessionID, parts: [{ type: "text", text }] },
        { throwOnError: true },
      )
      publish("prompted", "")
    } catch {
      publish("failure", "OpenCode could not start the conversation")
    }
  },
}
