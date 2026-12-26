#include <stdint.h>
#include <stddef.h>
#include "common.h"
#define PRELOADER_DST 0x00200d00u
#define PRELOADER_LEN 0x23c3cu
#define VERIFY_PRODKEY_CALL 0x00201e6eu
#define PRELOADER_ENTRY      0x00201000u
#define BOOTARG_PTR          0x00102180u
#define GFH_MAGIC            0x014d4d4du
extern void stage3_jump(uint32_t entry, uint32_t r4val) __attribute__((noreturn));
extern void verify_prodkey_stub(void);
static void patch_call(uint32_t site, void (*tramp)(void)) {
    int32_t off = (int32_t)((uint32_t)tramp - (site + 4));
    uint32_t S=((uint32_t)off>>24)&1u, I1=((uint32_t)off>>23)&1u, I2=((uint32_t)off>>22)&1u;
    uint32_t imm10=((uint32_t)off>>12)&0x3ffu, imm11=((uint32_t)off>>1)&0x7ffu;
    uint32_t J1=(~(I1^S))&1u, J2=(~(I2^S))&1u;
    *(volatile uint32_t *)site = (0xF000u|(S<<10)|imm10)|((0xD000u|(J1<<13)|(J2<<11)|imm11)<<16);
}
static void mark(uint32_t value) { send_dword(value); }
static void halt(void) { while (1) {} }
int main(void) {
    mark(0x7EAD0001u);
    int r = recv_data((void *)PRELOADER_DST, PRELOADER_LEN, 0);
    mark(0x7EAD0002u | ((uint32_t)r & 0xffu));
    uint32_t w0 = *(volatile uint32_t *)PRELOADER_DST;
    mark(w0);
    if (w0 != GFH_MAGIC) { mark(0x7EADBAD0u); halt(); }
    patch_call(VERIFY_PRODKEY_CALL, verify_prodkey_stub);
    mark(0xBB000200u);
    mark(*(volatile uint32_t *)VERIFY_PRODKEY_CALL);
    stage3_jump(PRELOADER_ENTRY, BOOTARG_PTR);
    halt();
}
