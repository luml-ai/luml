import { RelayKindEnum, RelayStatusEnum, type Relay } from '@/lib/api/relays/interfaces'
import type { Choice } from '@luml/lui'

function relayOptionName(relay: Relay): string {
  const marks = [
    relay.kind === RelayKindEnum.managed ? 'managed' : null,
    relay.status === RelayStatusEnum.draining ? 'draining' : null,
  ].filter(Boolean)
  return marks.length ? `${relay.label} (${marks.join(', ')})` : relay.label
}

export function getRelayOptions(relays: Relay[], currentRelayId: string | null = null): Choice[] {
  return relays
    .filter((relay) => relay.status === RelayStatusEnum.enabled || relay.id === currentRelayId)
    .map((relay) => ({ value: relay.id, label: relayOptionName(relay) }))
}
