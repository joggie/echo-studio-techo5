#include <stdint.h>
extern void *memset(void *, int, unsigned int);
extern void *memcpy(void *, const void *, unsigned int);
void __aeabi_memclr(void *d, unsigned int n) { memset(d, 0, n); }
void __aeabi_memclr4(void *d, unsigned int n) { memset(d, 0, n); }
void __aeabi_memclr8(void *d, unsigned int n) { memset(d, 0, n); }
void __aeabi_memset(void *d, unsigned int n, int c) { memset(d, c, n); }
void __aeabi_memset4(void *d, unsigned int n, int c) { memset(d, c, n); }
void __aeabi_memset8(void *d, unsigned int n, int c) { memset(d, c, n); }
void __aeabi_memcpy(void *d, const void *s, unsigned int n) { memcpy(d, s, n); }
void __aeabi_memcpy4(void *d, const void *s, unsigned int n) { memcpy(d, s, n); }
void __aeabi_memcpy8(void *d, const void *s, unsigned int n) { memcpy(d, s, n); }
unsigned __aeabi_uidiv(unsigned num, unsigned den) {
    unsigned q = 0, r = 0;
    if (!den) return 0xffffffffu;
    for (int i = 31; i >= 0; i--) {
        r = (r << 1) | ((num >> i) & 1u);
        if (r >= den) { r -= den; q |= (1u << i); }
    }
    return q;
}
unsigned __aeabi_uidivmod(unsigned num, unsigned den, unsigned *rem) {
    unsigned q = __aeabi_uidiv(num, den);
    *rem = num - q * den;
    return q;
}
