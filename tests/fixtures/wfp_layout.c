/* Layout only: no WFP calls, engine, device, socket, or Windows setting access. */
#include <windows.h>
#include <fwpmu.h>
#include <stddef.h>
#include <stdio.h>

#define SIZE(type) printf("\"" #type ".size\":%zu,", sizeof(type))
#define OFFSET(type, member) printf("\"" #type "." #member "\":%zu,", offsetof(type, member))

int main(void) {
    printf("{");
    SIZE(GUID); SIZE(FWP_BYTE_BLOB); SIZE(FWP_VALUE0); SIZE(FWP_CONDITION_VALUE0);
    SIZE(FWPM_DISPLAY_DATA0); SIZE(FWPM_SESSION0); SIZE(FWPM_SUBLAYER0);
    SIZE(FWPM_FILTER_CONDITION0); SIZE(FWPM_ACTION0); SIZE(FWPM_FILTER0);
    OFFSET(FWP_VALUE0, type); OFFSET(FWP_VALUE0, uint64);
    OFFSET(FWPM_SESSION0, flags); OFFSET(FWPM_SESSION0, sid);
    OFFSET(FWPM_SUBLAYER0, providerData); OFFSET(FWPM_SUBLAYER0, weight);
    OFFSET(FWPM_FILTER_CONDITION0, conditionValue);
    OFFSET(FWPM_FILTER0, flags); OFFSET(FWPM_FILTER0, providerKey);
    OFFSET(FWPM_FILTER0, providerData); OFFSET(FWPM_FILTER0, layerKey);
    OFFSET(FWPM_FILTER0, subLayerKey); OFFSET(FWPM_FILTER0, weight);
    OFFSET(FWPM_FILTER0, filterCondition); OFFSET(FWPM_FILTER0, action);
    OFFSET(FWPM_FILTER0, rawContext); OFFSET(FWPM_FILTER0, filterId);
    OFFSET(FWPM_FILTER0, effectiveWeight);
    printf("\"FWP_SID\":%d,\"FWP_ACTION_BLOCK\":%d}", FWP_SID, FWP_ACTION_BLOCK);
    return 0;
}
