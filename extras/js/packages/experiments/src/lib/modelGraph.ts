export interface ModelGraphData {
  nodes: { id: string; type: string; module?: string; scope?: string }[]
  edges: { from: string; to: string; shape?: number[] }[]
  modules?: Record<string, string>
}

export interface GraphItem {
  id: string
  type: string
  module?: string
  kind: 'layer' | 'module' | 'stack' | 'op' | 'io'
  children: GraphItem[]
  parent?: GraphItem
  members?: string[]
}

// Module paths describe containment. Node IDs describe calls, including repeated calls.
export function graphTree(graph: ModelGraphData) {
  const root: GraphItem = { id: 'root', type: '', kind: 'module', children: [] }
  const modules = new Map(Object.entries(graph.modules ?? {}))
  const byPath = new Map<string, GraphItem>()
  const calls = new Map<string, GraphItem>()
  const layers: GraphItem[] = []
  for (const node of graph.nodes) {
    const parts = (node.module ?? node.scope ?? '').split('.')
    if (node.module !== undefined) parts.pop()
    let parent = root
    for (const part of parts) {
      if (!part) continue
      const path = parent.module ? parent.module + '.' + part : part
      let group = byPath.get(path)
      if (!group) {
        const type = modules.get(path) ?? 'Module'
        group = { id: 'm' + byPath.size, module: path, type, kind: 'module', children: [], parent }
        parent.children.push(group)
        byPath.set(path, group)
        layers.push(group)
      }
      parent = group
    }
    const kind = node.module !== undefined ? 'layer' : node.scope !== undefined ? 'op' : 'io'
    const item: GraphItem = {
      id: 'n' + calls.size,
      type: kind === 'io' ? node.id : node.type,
      module: node.module,
      kind,
      children: [],
      parent,
    }
    parent.children.push(item)
    calls.set(node.id, item)
    if (kind === 'layer') layers.push(item)
  }

  // A numbered container (layers.0, layers.1, ...) is itself the stack.
  // Named siblings such as block0 and block1 can share a parent with other layers.
  const groups = [...byPath.values()]
  for (const parent of [root, ...groups]) {
    const numbered = new Map<string, GraphItem[]>()
    for (const child of parent.children) {
      const match = child.module?.match(/^(.*?)(\d+)$/)
      if (!match) continue
      const prefix = match[1]!
      if (!numbered.has(prefix)) numbered.set(prefix, [])
      numbered.get(prefix)!.push(child)
    }
    for (const [prefix, children] of numbered) {
      const members = [...new Set(children.map((child) => child.module!))]
      if (members.length < 2) continue
      const type = children[0]!.type
      const sameType = children.every((child) => child.type === type)
      if (
        parent !== root &&
        children.length === parent.children.length &&
        prefix === parent.module + '.'
      ) {
        parent.kind = 'stack'
        if (sameType) parent.type = type
        parent.members = members
        continue
      }
      const stack: GraphItem = {
        id: 's' + groups.length,
        type: sameType ? type : 'Module',
        kind: 'stack',
        module: prefix.replace(/\.$/, '') || graph.modules?.[''] || 'layers',
        children,
        members,
        parent,
      }
      groups.push(stack)
      for (const child of children) child.parent = stack
      parent.children = parent.children.flatMap((item) =>
        item === children[0] ? [stack] : item.parent === stack ? [] : [item],
      )
    }
  }
  return { root, groups, calls, layers, byPath }
}

interface Box {
  item: GraphItem
  x: number
  y: number
  width: number
  height: number
  children: Box[]
  rank: number
  incoming: number
  next: Box[]
}

export function layoutGraph(
  tree: ReturnType<typeof graphTree>,
  edges: ModelGraphData['edges'],
  expanded: Set<string>,
) {
  const boxes = new Map<string, Box>()
  const queue = [tree.root]
  for (const item of queue) {
    const folded = item !== tree.root && !expanded.has(item.id)
    const box: Box = {
      item,
      x: 0,
      y: 0,
      width: 200,
      height: item.module === undefined ? 24 : 52,
      children: [],
      rank: 0,
      incoming: 0,
      next: [],
    }
    boxes.set(item.id, box)
    if (item.parent) boxes.get(item.parent.id)!.children.push(box)
    if (!folded) for (const child of item.children) queue.push(child)
  }

  // Redirect calls to their visible ancestors before ranking any nodes.
  const paths = new Map<string, Box[]>()
  for (const [id, call] of tree.calls) {
    const path: Box[] = []
    for (let item: GraphItem | undefined = call; item?.parent; item = item.parent) {
      const box = boxes.get(item.id)
      if (box) path.push(box)
    }
    paths.set(id, path.reverse())
  }
  const links = new Map<
    string,
    { id: string; source: string; target: string; shapes: Set<string>; via?: number }
  >()
  for (const edge of edges) {
    const from = paths.get(edge.from)!
    const to = paths.get(edge.to)!
    const source = from[from.length - 1]!.item.id
    const target = to[to.length - 1]!.item.id
    if (source === target) continue
    const id = source + '-' + target
    const existing = links.get(id)
    const shapes = existing?.shapes ?? new Set<string>()
    if (edge.shape) shapes.add(edge.shape.join(' × ') || '[]')
    if (existing) continue
    links.set(id, { id, source, target, shapes })
    // Only the two siblings directly below the common frame constrain each other.
    let i = 0
    while (from[i] === to[i]) i++
    from[i]!.next.push(to[i]!)
    to[i]!.incoming++
  }

  // Pack independent branches side by side, measuring inner frames first.
  const ordered = [...boxes.values()]
  for (const frame of ordered.slice().reverse()) {
    if (!frame.children.length) continue
    const ready = frame.children.filter((child) => !child.incoming)
    for (const child of ready) {
      for (const next of child.next) {
        next.rank = Math.max(next.rank, child.rank + 1)
        if (!--next.incoming) ready.push(next)
      }
    }
    const rows: Box[][] = []
    for (const child of frame.children) (rows[child.rank] ??= []).push(child)
    const padding = frame.item === tree.root ? 0 : 24
    let top = padding ? 44 : 0
    for (const row of rows) {
      let width = 0
      let height = 0
      for (const child of row) {
        child.x = width
        child.y = top
        width += child.width + 32
        height = Math.max(height, child.height + (child.item.kind === 'stack' ? 8 : 0))
      }
      width -= 32
      for (const child of row) child.x -= width / 2
      frame.width = Math.max(frame.width, width + 2 * padding)
      top += height + 32
    }
    frame.height = top - 32 + padding
  }
  for (const parent of ordered) {
    for (const child of parent.children) {
      child.x += parent.x + parent.width / 2
      child.y += parent.y
    }
  }
  // Route a residual connection around the intervening cards. Edges to the
  // next row can use the canvas's normal top-to-bottom curve.
  const nearest = new Map<string, number>()
  for (const { source, target } of links.values()) {
    nearest.set(source, Math.min(nearest.get(source) ?? Infinity, boxes.get(target)!.y))
  }
  for (const link of links.values()) {
    const from = boxes.get(link.source)!
    const to = boxes.get(link.target)!
    if (to.y <= from.y || to.y - nearest.get(link.source)! >= 56) {
      link.via = Math.max(from.x + from.width, to.x + to.width) + 16
    }
  }
  boxes.delete(tree.root.id)
  return { boxes, links: [...links.values()] }
}
