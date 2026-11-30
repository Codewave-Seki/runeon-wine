/* LGPL-2.1-or-later. Checks IP_TTL and IP_DONTFRAGMENT on a dual-stack IPv6
 * socket (0216). macOS fails IPPROTO_IP options on an AF_INET6 socket, so the
 * unpatched ntdll returns WSAEINVAL where Windows applies them to the
 * socket's IPv4 traffic. Each case is run on an AF_INET socket and on an
 * AF_INET6 UDP socket with IPV6_V6ONLY 0, and the two must give the same
 * result, value and length: the default TTL, set and read back (1, 64, 255,
 * 0, -1, 256), option lengths of 1 to 8 bytes, IP_DONTFRAGMENT on and off. An
 * AF_INET6 socket with IPV6_V6ONLY 1 must still fail IP_TTL.
 *
 *   dual-stack-ipv4-options-probe.exe on    expects the policy
 *                                           DualStackIPv4Options = 1
 *   dual-stack-ipv4-options-probe.exe off   expects the unpatched result:
 *                                           every dual-stack case fails
 *
 * Does not check that datagrams carry the TTL or the DF bit, TCP sockets,
 * multicast options, or IPv6 traffic, which the IPv6 option also reaches.
 * Uses loopback only and closes its sockets. */
#include <winsock2.h>
#include <ws2tcpip.h>
#include <stdio.h>
#include <string.h>

static int failures, passes;

#define CHECK(condition, ...) do { if (!(condition)) { \
    printf("FAIL: "); printf(__VA_ARGS__); printf(" (line %d)\n", __LINE__); \
    ++failures; } else ++passes; } while (0)

struct result { int ret, error, len; unsigned char data[8]; };

static SOCKET make_socket(int family, DWORD v6only)
{
    SOCKET s = socket(family, SOCK_DGRAM, IPPROTO_UDP);
    if (s != INVALID_SOCKET && family == AF_INET6)
        setsockopt(s, IPPROTO_IPV6, IPV6_V6ONLY, (char *)&v6only, sizeof(v6only));
    return s;
}

static struct result do_set(SOCKET s, int option, const void *value, int len)
{
    struct result r = {0};
    r.ret = setsockopt(s, IPPROTO_IP, option, value, len);
    r.error = r.ret ? WSAGetLastError() : 0;
    return r;
}

static struct result do_get(SOCKET s, int option, int len)
{
    struct result r;
    memset(&r, 0xcc, sizeof(r));
    r.len = len;
    r.ret = getsockopt(s, IPPROTO_IP, option, (char *)r.data, &r.len);
    r.error = r.ret ? WSAGetLastError() : 0;
    if (r.ret) r.len = -1;
    return r;
}

static int same(const struct result *a, const struct result *b)
{
    return a->ret == b->ret && a->error == b->error && a->len == b->len
            && (a->ret || a->len <= 0 || !memcmp(a->data, b->data, a->len));
}

static void compare(const char *what, struct result v4, struct result v6, int on)
{
    if (on)
        CHECK(same(&v4, &v6), "%s: AF_INET ret %d error %d len %d, dual-stack ret %d error %d len %d",
                what, v4.ret, v4.error, v4.len, v6.ret, v6.error, v6.len);
    else
        CHECK(v6.ret && v6.error == WSAEINVAL, "%s: dual-stack ret %d error %d, expected WSAEINVAL",
                what, v6.ret, v6.error);
}

int main(int argc, char **argv)
{
    static const int ttls[] = {1, 64, 255, 0, -1, 256};
    int on = argc > 1 && !strcmp(argv[1], "on"), value, len, i;
    SOCKET v4, v6, v6only;
    struct sockaddr_in6 any6 = {0};
    char what[64];
    WSADATA data;

    if (argc < 2 || (strcmp(argv[1], "on") && strcmp(argv[1], "off")))
    {
        printf("usage: %s on|off\n", argv[0]);
        return 2;
    }
    WSAStartup(MAKEWORD(2, 2), &data);
    v4 = make_socket(AF_INET, 0);
    v6 = make_socket(AF_INET6, 0);
    v6only = make_socket(AF_INET6, 1);
    if (v4 == INVALID_SOCKET || v6 == INVALID_SOCKET || v6only == INVALID_SOCKET)
    {
        printf("FAIL: socket() error %d\n", WSAGetLastError());
        return 1;
    }
    any6.sin6_family = AF_INET6;
    bind(v6, (struct sockaddr *)&any6, sizeof(any6));

    /* the default, before any set */
    for (len = 1; len <= 8; len *= 2)
    {
        sprintf(what, "default IP_TTL, length %d", len);
        compare(what, do_get(v4, IP_TTL, len), do_get(v6, IP_TTL, len), on);
    }
    for (i = 0; i < ARRAYSIZE(ttls); ++i)
    {
        value = ttls[i];
        sprintf(what, "set IP_TTL %d", value);
        compare(what, do_set(v4, IP_TTL, &value, sizeof(value)), do_set(v6, IP_TTL, &value, sizeof(value)), on);
        sprintf(what, "IP_TTL after setting %d", value);
        compare(what, do_get(v4, IP_TTL, 4), do_get(v6, IP_TTL, 4), on);
    }
    value = 100;
    for (len = 1; len <= 8; ++len)
    {
        sprintf(what, "set IP_TTL 100, length %d", len);
        compare(what, do_set(v4, IP_TTL, &value, len), do_set(v6, IP_TTL, &value, len), on);
        sprintf(what, "IP_TTL, length %d", len);
        compare(what, do_get(v4, IP_TTL, len), do_get(v6, IP_TTL, len), on);
    }
    for (i = 0; i < 2; ++i)
    {
        value = !i;
        sprintf(what, "set IP_DONTFRAGMENT %d", value);
        compare(what, do_set(v4, IP_DONTFRAGMENT, &value, sizeof(value)),
                do_set(v6, IP_DONTFRAGMENT, &value, sizeof(value)), on);
        sprintf(what, "IP_DONTFRAGMENT after setting %d", value);
        compare(what, do_get(v4, IP_DONTFRAGMENT, 4), do_get(v6, IP_DONTFRAGMENT, 4), on);
    }

    value = 64;
    i = setsockopt(v6only, IPPROTO_IP, IP_TTL, (char *)&value, sizeof(value));
    CHECK(i && WSAGetLastError() == WSAEINVAL, "IPV6_V6ONLY socket: IP_TTL ret %d error %d", i, WSAGetLastError());

    closesocket(v4);
    closesocket(v6);
    closesocket(v6only);
    WSACleanup();
    printf("%s: %d passed, %d failed\n", on ? "on" : "off", passes, failures);
    return !!failures;
}
