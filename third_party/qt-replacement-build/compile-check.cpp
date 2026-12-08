#include <openssl/ssl.h>
#if !defined(_WIN64) || !defined(OPENSSL_SYS_WINDOWS)
#error Wrong target platform
#endif
#if OPENSSL_VERSION_MAJOR != 3 || OPENSSL_VERSION_MINOR != 5 || OPENSSL_VERSION_PATCH != 9
#error Unexpected OpenSSL headers
#endif
#ifdef OPENSSL_NO_DTLS
#error DTLS disabled
#endif
static_assert(sizeof(void*) == 8);
static_assert(DTLS1_2_VERSION == 0xFEFD);
int header_probe() { return 0; }
