#pragma once

/* vitaCompanionKernelRecoverSet and vitaCompanionKernelRecoverState. */
int vitacompanion_recover_set(unsigned int flags);
int vitacompanion_recover_state(void);
/* Ends everything, before the module is unloaded. */
void vitacompanion_recover_term(void);
