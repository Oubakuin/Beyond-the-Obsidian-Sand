export const name = 'almr-control'
export const inject = ['agents', 'compaction', 'workspaceRegistry', 'sessionPersistence']

const setupEvents = new Set(['approval/policy', 'permission/preset', 'sandbox/mode', 'session/end-seed', 'model/selection'])
const historyReadLimit = 128

async function historyKind(persistence, sessionId, signal) {
  try {
    const handle = await persistence.open(sessionId, 'read', { signal })
    try {
      const { events } = await handle.read(0, historyReadLimit, { signal })
      if (events.length === historyReadLimit) return 'chat'
      if (events.every(event => setupEvents.has(event.type))) return 'empty'
      const prompts = events.filter(event => event.type === 'user/message' && event.data.source?.kind === 'user')
      const content = prompts[0]?.data.content
      if (prompts.length === 1 && content?.length === 1 && content[0].type === 'text'
          && content[0].text === '只回复 OK。无需使用工具。') return 'probe'
      return 'chat'
    } finally {
      await handle.close()
    }
  } catch {
    // Leave history visible if this version or backend cannot classify it.
    return 'chat'
  }
}

export function apply(ctx) {
  const send = message => process.send?.({ almr: { jsonrpc: '2.0', ...message } }, () => {})
  const stopping = new AbortController()
  const pending = new Set()

  async function handle({ method, id, params }) {
    try {
      if (method === 'almr/historyInfo') {
        const ids = params?.sessionIds
        if (!Array.isArray(ids) || ids.length > 16) throw new Error()
        const kinds = await Promise.all(ids.map(sessionId => historyKind(ctx.sessionPersistence, sessionId, stopping.signal)))
        send({ id, result: { kinds } })
        return
      }
      const sessionId = params?.sessionId
      if (typeof sessionId !== 'string' || !sessionId || sessionId.length > 256) throw new Error()
      if (method === 'almr/delete') {
        const deleted = await ctx.workspaceRegistry.deleteSession(sessionId)
        send({ id, result: { deleted } })
      } else if (method === 'almr/compact') {
        const agent = ctx.agents.get(sessionId)
        if (!agent) throw new Error()
        const result = await ctx.compaction.compactNow(agent, stopping.signal)
        send({ id, result: { items: result?.shadowedSeqs.length ?? 0 } })
      }
    } catch (error) {
      // Send only the error class; paths, model output, and provider errors stay local.
      send({ id, error: { code: -32603, data: { kind: error?.name } } })
    }
  }
  const receive = message => {
    if (!['almr/compact', 'almr/delete', 'almr/historyInfo'].includes(message?.almr?.method)) return
    const operation = handle(message.almr)
    pending.add(operation)
    void operation.then(() => pending.delete(operation))
  }
  ctx.effect(() => {
    process.on('message', receive)
    send({ method: 'almr/ready', params: {
      canCompact: true, canDelete: ctx.sessionPersistence.capabilities().delete, canClassifyHistory: true,
    } })
    return async () => {
      process.off('message', receive)
      stopping.abort()
      await Promise.allSettled(pending)
    }
  })
}
