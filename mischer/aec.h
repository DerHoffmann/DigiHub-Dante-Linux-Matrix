#pragma once
#ifdef __cplusplus
extern "C" {
#endif
typedef struct Aec Aec;
Aec *aec_neu(void);
void aec_reset(Aec *a);
/* mikro wird ersetzt; gehoert ist das, was der Client zuletzt bekommen hat (wird ueberschrieben) */
int aec_block(Aec *a, float *const mikro[2], float *const gehoert[2]);
#ifdef __cplusplus
}
#endif
