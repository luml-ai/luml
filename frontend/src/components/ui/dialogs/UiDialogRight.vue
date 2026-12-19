<script lang="ts">
import { LuiDrawer, type FooterActions } from '@luml/lui'

export type { FooterActions }
export type FooterButton = NonNullable<FooterActions['leftButton']>
export default LuiDrawer
</script>
