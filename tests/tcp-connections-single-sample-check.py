#!/usr/bin/env python3
"""Compile the patched get_tcp_connections handler against stub sockets (0210),
and the patched nsiproxy TCP and UDP table callers on top of the server (0211).

The handler, is_tcp_socket(), enum_tcp_connections(), set_reply_data_size(),
set_reply_data_ptr() and union tcp_connection are taken from the patched
tree. Stubs provide the sockets, the handle walk and mem_alloc(), which fills
new blocks with 0xa5 and can be made to fail. A socket's TCP state is
scripted per handle walk, so a state can change between two walks as it can
between the two passes of the unpatched handler. Built with AddressSanitizer
and UndefinedBehaviorSanitizer, it checks stable IPv4/IPv6 tables for no
filter, ESTAB and LISTEN, a match count growing (including a new connection
enumerated before an established one) and shrinking, all matches
disappearing, zero, exact and insufficient capacity, more TCP sockets than
capacity, allocation failure, including one with TCP sockets but no match,
which must stay an empty success, and an error set by get_unix_fd(), which
must be kept. Every reply must hold exactly the entries it declares, with no
0xa5 byte, each socket's state must be read once, and the only allocation
must be the reply buffer handed to the reply.

The nsiproxy tcp_conns_enumerate_all() and udp_endpoint_enumerate_all()
(0211) are then run for every case, on the patched get_tcp_connections and
the unchanged get_udp_endpoints handler, with buffers of the case's capacity
(count-only for zero); UDP-only cases add UDP success, allocation failure,
count-only and insufficient capacity. A server status other than success or
buffer too small must be returned with the count and the caller's buffers
untouched, and no returned row may hold unfilled server bytes.

Given the unpatched tree as a second argument, the cases whose states do not
change are also run against the unpatched handler and must match it byte for
byte, status and count included; the unpatched callers, on the same server
handlers, must match the patched ones on the success and buffer-too-small
paths and must return unfilled rows as success on allocation failure. It
does not run Wine, real sockets, the nsiproxy device or the nsi and iphlpapi
callers. The name refresh 0230 adds to enum_tcp_connections() is stubbed
out here; tests/connected-socket-name-check.py checks it.
"""
from pathlib import Path
import subprocess
import sys
import tempfile

PRELUDE = r'''
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef unsigned int process_id_t;
typedef unsigned int data_size_t;
typedef unsigned int MIB_TCP_STATE;
#define WS_SOCK_STREAM 1
#define WS_SOCK_DGRAM 2
#define WS_AF_INET 2
#define WS_AF_INET6 23
#define STATUS_BUFFER_TOO_SMALL 0xc0000023u
#define STATUS_NO_MEMORY 0xc0000017u
#define STATUS_PIPE_DISCONNECTED 0xc00000b0u
#define FD_ERROR 0x100  /* scripted state flag: get_unix_fd() fails, as for a socket without a Unix fd */
#define min(a,b) (((a) < (b)) ? (a) : (b))
struct object_ops { int unused; };
static const struct object_ops sock_ops;
struct object { const struct object_ops *ops; };
struct process { process_id_t id; };
struct sock
{
    struct object obj;
    int type, family, *fd;
    struct
    {
        struct { struct { unsigned int WS_s_addr; } sin_addr; unsigned int sin_port; } in;
        struct { unsigned char sin6_addr[16]; unsigned int sin6_scope_id, sin6_port; } in6;
    } addr, peer_addr;
    unsigned int peer_addr_len;
};
struct get_tcp_connections_request { MIB_TCP_STATE state_filter; };
struct get_tcp_connections_reply { unsigned int count; };
struct get_udp_endpoints_request { int unused; };
struct get_udp_endpoints_reply { unsigned int count; };
struct thread { void *reply_data; data_size_t reply_size; };
static struct thread thread_stub;
static struct thread *current = &thread_stub;
#define DECL_HANDLER(name) \
    static void handle_##name( const struct name##_request *req, struct name##_reply *reply )

#define MAX_SOCKETS 5
static struct sock sockets[MAX_SOCKETS];
static int fds[MAX_SOCKETS];
static unsigned int socket_count, states[MAX_SOCKETS][2], reads[MAX_SOCKETS];
static unsigned int walks, error, max_bytes, fail_alloc, allocs;
static void *last_alloc;

static void set_error( unsigned int status ) { error = status; }
static void clear_error(void) { set_error( 0 ); }
/* A failing get_unix_fd() sets an error; getsockopt() on its -1 fails and
 * get_tcp_socket_state() reports ESTAB, so the scripted state stays usable. */
static int get_unix_fd( int *fd )
{
    if (states[*fd][0] & FD_ERROR) set_error( STATUS_PIPE_DISCONNECTED );
    return *fd;
}
/* The state seen depends on which handle walk reads it: walk 1 or walk 2+. */
static MIB_TCP_STATE get_tcp_socket_state( int fd )
{
    reads[fd]++;
    return states[fd][walks > 1] & ~FD_ERROR;
}
/* 0230 rereads a stored name that has port 0; the stub sockets never have one. */
#define MIB_TCP_STATE_ESTAB 5
static void refresh_connected_name( struct sock *sock ) { (void)sock; }
static data_size_t get_reply_max_size(void) { return max_bytes; }
static void *mem_alloc( size_t size )
{
    void *ptr = fail_alloc ? NULL : malloc( size );
    allocs++;
    if (ptr) memset( ptr, 0xa5, size );
    else set_error( STATUS_NO_MEMORY );
    last_alloc = ptr;
    return ptr;
}
static void enum_handles_of_type( const struct object_ops *ops,
                                  int (*cb)(struct process *, struct object *, void *), void *user )
{
    unsigned int i;
    assert( ops == &sock_ops );
    walks++;
    for (i = 0; i < socket_count; i++)
    {
        struct process process = { 0x100 + i };
        if (cb( &process, &sockets[i].obj, user )) break;
    }
}
'''

CHECKS = r'''
#define ESTAB 5
#define LISTEN 2
#define SYN_SENT 3
#define CLOSE_WAIT 8
#define V4 WS_SOCK_STREAM, WS_AF_INET
#define V6 WS_SOCK_STREAM, WS_AF_INET6
#define UDP WS_SOCK_DGRAM, WS_AF_INET

struct scenario
{
    const char *name;
    int stable;              /* states equal in both walks: compared with the unpatched handler */
    MIB_TCP_STATE filter;
    unsigned int capacity;   /* entries the caller's buffer holds */
    unsigned int fail_alloc;
    unsigned int expect_status, expect_count;
    const char *expect_ports; /* local ports of the returned entries, in order */
    struct { int type, family; unsigned int state[2]; } socks[MAX_SOCKETS];
};

static const struct scenario scenarios[] =
{
    { "stable_all", 1, 0, 8, 0, 0, 4, "1001,1002,1004,1005,",
      { { V4, { ESTAB, ESTAB } }, { V6, { LISTEN, LISTEN } }, { UDP, { ESTAB, ESTAB } },
        { V4, { LISTEN, LISTEN } }, { V6, { ESTAB, ESTAB } } } },
    { "stable_estab", 1, ESTAB, 8, 0, 0, 2, "1001,1005,",
      { { V4, { ESTAB, ESTAB } }, { V6, { LISTEN, LISTEN } }, { UDP, { ESTAB, ESTAB } },
        { V4, { LISTEN, LISTEN } }, { V6, { ESTAB, ESTAB } } } },
    { "stable_listen", 1, LISTEN, 8, 0, 0, 2, "1002,1004,",
      { { V4, { ESTAB, ESTAB } }, { V6, { LISTEN, LISTEN } }, { UDP, { ESTAB, ESTAB } },
        { V4, { LISTEN, LISTEN } }, { V6, { ESTAB, ESTAB } } } },
    { "no_sockets", 1, ESTAB, 8, 0, 0, 0, "", { { 0, 0, { 0, 0 } } } },
    { "no_matches", 1, ESTAB, 8, 0, 0, 0, "",
      { { V4, { LISTEN, LISTEN } }, { V6, { SYN_SENT, SYN_SENT } } } },
    { "count_only", 1, ESTAB, 0, 0, STATUS_BUFFER_TOO_SMALL, 2, "",
      { { V4, { ESTAB, ESTAB } }, { V6, { ESTAB, ESTAB } } } },
    { "count_only_no_matches", 1, ESTAB, 0, 0, 0, 0, "",
      { { V4, { LISTEN, LISTEN } } } },
    { "exact_capacity", 1, ESTAB, 2, 0, 0, 2, "1001,1002,",
      { { V4, { ESTAB, ESTAB } }, { V6, { ESTAB, ESTAB } }, { V4, { LISTEN, LISTEN } } } },
    { "insufficient", 1, ESTAB, 2, 0, STATUS_BUFFER_TOO_SMALL, 3, "",
      { { V4, { ESTAB, ESTAB } }, { V6, { ESTAB, ESTAB } }, { V4, { ESTAB, ESTAB } } } },
    { "sockets_over_capacity", 1, ESTAB, 2, 0, 0, 2, "1002,1004,",
      { { V4, { LISTEN, LISTEN } }, { V6, { ESTAB, ESTAB } }, { V4, { LISTEN, LISTEN } },
        { V6, { ESTAB, ESTAB } } } },
    { "alloc_failure", 1, ESTAB, 8, 1, STATUS_NO_MEMORY, 2, "",
      { { V4, { ESTAB, ESTAB } }, { V6, { ESTAB, ESTAB } } } },
    { "alloc_failure_insufficient", 1, ESTAB, 1, 1, STATUS_BUFFER_TOO_SMALL, 2, "",
      { { V4, { ESTAB, ESTAB } }, { V6, { ESTAB, ESTAB } } } },
    /* The patched handler allocates before reading any state; with no match
     * the result must stay an empty success, as in the original; an nsiproxy
     * without 0211 would turn an error into unfilled rows. */
    { "alloc_failure_no_match", 1, ESTAB, 8, 1, 0, 0, "",
      { { V4, { LISTEN, LISTEN } }, { V6, { SYN_SENT, SYN_SENT } } } },
    /* An error get_unix_fd() sets during the walk is kept, as before. */
    { "fd_error", 1, ESTAB, 8, 0, STATUS_PIPE_DISCONNECTED, 2, "1001,1002,",
      { { V4, { ESTAB, ESTAB } }, { V6, { ESTAB | FD_ERROR, ESTAB | FD_ERROR } } } },
    { "fd_error_alloc_failure_no_match", 1, LISTEN, 8, 1, STATUS_PIPE_DISCONNECTED, 0, "",
      { { V4, { ESTAB, ESTAB } }, { V6, { ESTAB | FD_ERROR, ESTAB | FD_ERROR } } } },
    /* UDP sockets only: the TCP handler sees no socket; these drive the UDP caller. */
    { "udp_success", 1, ESTAB, 8, 0, 0, 0, "",
      { { UDP, { ESTAB, ESTAB } }, { WS_SOCK_DGRAM, WS_AF_INET6, { ESTAB, ESTAB } } } },
    { "udp_alloc_failure", 1, ESTAB, 8, 1, 0, 0, "",
      { { UDP, { ESTAB, ESTAB } }, { WS_SOCK_DGRAM, WS_AF_INET6, { ESTAB, ESTAB } } } },
    { "udp_count_only", 1, ESTAB, 0, 0, 0, 0, "",
      { { UDP, { ESTAB, ESTAB } }, { WS_SOCK_DGRAM, WS_AF_INET6, { ESTAB, ESTAB } } } },
    { "udp_insufficient", 1, ESTAB, 2, 0, 0, 0, "",
      { { UDP, { ESTAB, ESTAB } }, { UDP, { ESTAB, ESTAB } }, { UDP, { ESTAB, ESTAB } } } },
    { "growth_1_to_2", 0, ESTAB, 8, 0, 0, 2, "1001,1002,",
      { { V4, { ESTAB, ESTAB } }, { V4, { SYN_SENT, ESTAB } } } },
    { "growth_before_stable", 0, ESTAB, 8, 0, 0, 2, "1001,1002,",
      { { V4, { SYN_SENT, ESTAB } }, { V6, { ESTAB, ESTAB } } } },
    { "growth_over_capacity", 0, ESTAB, 1, 0, STATUS_BUFFER_TOO_SMALL, 2, "",
      { { V4, { SYN_SENT, ESTAB } }, { V6, { ESTAB, ESTAB } } } },
    { "shrink_2_to_1", 0, ESTAB, 8, 0, 0, 1, "1001,",
      { { V4, { ESTAB, ESTAB } }, { V6, { ESTAB, CLOSE_WAIT } } } },
    { "all_disappear", 0, ESTAB, 8, 0, 0, 0, "",
      { { V4, { ESTAB, CLOSE_WAIT } }, { V6, { ESTAB, CLOSE_WAIT } } } },
};

static void setup( const struct scenario *s )
{
    unsigned int i, j;

    memset( sockets, 0, sizeof(sockets) );
    memset( reads, 0, sizeof(reads) );
    socket_count = walks = error = allocs = 0;
    last_alloc = NULL;
    fail_alloc = s->fail_alloc;
    max_bytes = s->capacity * sizeof(union tcp_connection);
    for (i = 0; i < MAX_SOCKETS && s->socks[i].type; i++)
    {
        struct sock *sock = &sockets[i];
        sock->obj.ops = &sock_ops;
        sock->type = s->socks[i].type;
        sock->family = s->socks[i].family;
        fds[i] = i;
        sock->fd = &fds[i];
        states[i][0] = s->socks[i].state[0];
        states[i][1] = s->socks[i].state[1];
        sock->addr.in.sin_addr.WS_s_addr = 0x0100007f + i;
        sock->addr.in.sin_port = sock->addr.in6.sin6_port = 1001 + i;
        sock->addr.in6.sin6_scope_id = 7 + i;
        for (j = 0; j < 16; j++) sock->addr.in6.sin6_addr[j] = sock->peer_addr.in6.sin6_addr[j] = 0x20 + i + j;
        if (s->socks[i].state[0] != LISTEN)
        {
            sock->peer_addr_len = 1;
            sock->peer_addr.in.sin_addr.WS_s_addr = 0x08080808;
            sock->peer_addr.in.sin_port = sock->peer_addr.in6.sin6_port = 443;
            sock->peer_addr.in6.sin6_scope_id = 3;
        }
        socket_count++;
    }
}

static int run( const struct scenario *s )
{
    struct get_tcp_connections_request req = { s->filter };
    struct get_tcp_connections_reply reply = { 0x5a5a5a5a };
    const union tcp_connection *rows;
    char ports[128] = "";
    unsigned int i, bad = 0;

    setup( s );
    current->reply_data = NULL;
    current->reply_size = 0;
    handle_get_tcp_connections( &req, &reply );
    rows = current->reply_data;

    printf( "%s status=%x count=%u bytes=%u data=", s->name, error, reply.count, current->reply_size );
    for (i = 0; i < current->reply_size; i++) printf( "%02x", ((unsigned char *)current->reply_data)[i] );
    printf( "\n" );

    for (i = 0; i < current->reply_size / sizeof(*rows); i++)
        snprintf( ports + strlen( ports ), sizeof(ports) - strlen( ports ), "%u,",
                  rows[i].common.family == WS_AF_INET ? rows[i].ipv4.local_port : rows[i].ipv6.local_port );
    for (i = 0; i < current->reply_size; i++)
        if (((unsigned char *)current->reply_data)[i] == 0xa5) bad = 1;
    if (error != s->expect_status || reply.count != s->expect_count || strcmp( ports, s->expect_ports )) bad = 1;
    if (error == STATUS_BUFFER_TOO_SMALL || error == STATUS_NO_MEMORY
        ? current->reply_size != 0 : current->reply_size != reply.count * sizeof(*rows)) bad = 1;
    for (i = 0; i < socket_count; i++)
        if (sockets[i].type == WS_SOCK_STREAM && reads[i] != 1) bad = 1;
    /* The handler may only allocate the reply buffer, and must hand it to the reply. */
    if (allocs > 1 || (last_alloc && current->reply_data != last_alloc)) bad = 1;
#ifndef PATCHED
    bad = 0;  /* the unpatched handler is only compared, not checked */
#endif
    if (bad) fprintf( stderr, "FAIL: %s ports=%s\n", s->name, ports );
    free( current->reply_data );  /* as send_reply() does */
    return bad;
}

int main( int argc, char **argv )
{
    unsigned int i;
    int failures = 0, stable_only = argc > 1;

    for (i = 0; i < sizeof(scenarios) / sizeof(scenarios[0]); i++)
        if (!stable_only || scenarios[i].stable) failures += run( &scenarios[i] );
    return failures != 0;
}
'''


# The nsiproxy callers run on top of the server handlers: the patched
# get_tcp_connections and the unchanged get_udp_endpoints. wine_server_call()
# copies the reply like the client side does; the caller's own buffers come
# from a malloc() that fills them with 0xa5.
CALLER_DEFS = {
    "tcp": r'''
#define CALL_HANDLER handle_get_tcp_connections
#define KEY_T struct nsi_tcp_conn_key
#define STAT_T struct nsi_tcp_conn_static
#define ENUMERATE( key, key_size, dyn, dyn_size, stat, stat_size, count ) \
    tcp_conns_enumerate_all( s->filter, key, key_size, NULL, 0, dyn, dyn_size, stat, stat_size, count )
#define ROW_UNFILLED( row ) (dyn[row].state == 0xa5a5a5a5u)
''',
    "udp": r'''
#define CALL_HANDLER handle_get_udp_endpoints
#define KEY_T struct nsi_udp_endpoint_key
#define STAT_T struct nsi_udp_endpoint_static
#define ENUMERATE( key, key_size, dyn, dyn_size, stat, stat_size, count ) \
    udp_endpoint_enumerate_all( key, key_size, NULL, 0, NULL, 0, stat, stat_size, count )
#define ROW_UNFILLED( row ) (stat[row].pid == 0xa5a5a5a5u)
''',
}
CALLER_STUBS = r'''
#include <stdint.h>
typedef unsigned int UINT, NTSTATUS;
typedef uintptr_t UINT_PTR;
typedef unsigned long long ULONGLONG;
typedef int BOOL;
#define STATUS_SUCCESS 0
#define STATUS_BUFFER_OVERFLOW 0x80000005u
#define TRACE(...) do { } while (0)
typedef struct { unsigned char bytes[16]; } IN6_ADDR;
typedef union
{
    struct { unsigned short sin_family, sin_port; struct { unsigned int WS_s_addr; } sin_addr; } Ipv4;
    struct { unsigned short sin6_family, sin6_port; unsigned int flow; IN6_ADDR sin6_addr; unsigned int sin6_scope_id; } Ipv6;
} SOCKADDR_INET;
struct ipv6_addr_scope { int unused; };
static struct ipv6_addr_scope *get_ipv6_addr_scope_table( unsigned int *size ) { *size = 0; return NULL; }
static UINT find_ipv6_addr_scope( const IN6_ADDR *addr, const struct ipv6_addr_scope *table, unsigned int size ) { return 0; }
static void *client_data;
static void *client_reply;
static void wine_server_set_reply( void *req, void *data, size_t size )
{
    client_data = data;
    max_bytes = size;
}
static NTSTATUS wine_server_call( void *req )
{
    CALL_HANDLER( req, client_reply );
    if (current->reply_size) memcpy( client_data, current->reply_data, current->reply_size );
    free( current->reply_data );
    current->reply_data = NULL;
    return error;
}
#define SERVER_START_REQ(name) do { \
    struct name##_request req_storage = { 0 }, *req = &req_storage; \
    struct name##_reply reply_storage = { 0 }, *reply = &reply_storage; \
    client_reply = reply;
#define SERVER_END_REQ } while (0)
static void *client_malloc( size_t size )
{
    void *ptr = malloc( size );
    assert( ptr );
    memset( ptr, 0xa5, size );
    return ptr;
}
#define malloc client_malloc
'''

# Each case calls the caller as NsiEnumerateObjectsAllParameters() would:
# with key, dynamic (TCP only) and static buffers of the scenario's capacity filled with
# 0x5a, or count-only with a count of 64 when the capacity is zero. It prints
# the status, the count before and after, every byte of the caller's buffers,
# how many of them changed and how many returned rows hold the 0xa5 of an
# unfilled server buffer.
CALLER_MAIN = r'''
#undef malloc
int main(void)
{
    unsigned int i, row;

    for (i = 0; i < sizeof(scenarios) / sizeof(scenarios[0]); i++)
    {
        const struct scenario *s = &scenarios[i];
        KEY_T key[8];
        struct nsi_tcp_conn_dynamic dyn[8];
        STAT_T stat[8];
        UINT_PTR count = s->capacity ? s->capacity : 64, in = count;
        UINT size = s->capacity ? 1 : 0;
        unsigned int poisoned = 0, touched = 0;
        NTSTATUS status;

        assert( s->capacity <= 8 );
        memset( key, 0x5a, sizeof(key) );
        memset( dyn, 0x5a, sizeof(dyn) );
        memset( stat, 0x5a, sizeof(stat) );
        setup( s );
        current->reply_data = NULL;
        current->reply_size = 0;
        status = ENUMERATE( size ? key : NULL, size * sizeof(*key), size ? dyn : NULL, size * sizeof(*dyn),
                            size ? stat : NULL, size * sizeof(*stat), &count );
        if (size && (status == STATUS_SUCCESS || status == STATUS_BUFFER_OVERFLOW))
            for (row = 0; row < count && row < 8; row++)
                if (ROW_UNFILLED( row )) poisoned++;
        for (row = 0; row < sizeof(key); row++) touched += ((unsigned char *)key)[row] != 0x5a;
        for (row = 0; row < sizeof(dyn); row++) touched += ((unsigned char *)dyn)[row] != 0x5a;
        for (row = 0; row < sizeof(stat); row++) touched += ((unsigned char *)stat)[row] != 0x5a;
        printf( "%s server=%x status=%x in=%lu count=%lu poisoned=%u touched=%u data=", s->name, error, status,
                (unsigned long)in, (unsigned long)count, poisoned, touched );
        for (row = 0; row < sizeof(key); row++) printf( "%02x", ((unsigned char *)key)[row] );
        for (row = 0; row < sizeof(dyn); row++) printf( "%02x", ((unsigned char *)dyn)[row] );
        for (row = 0; row < sizeof(stat); row++) printf( "%02x", ((unsigned char *)stat)[row] );
        printf( "\n" );
    }
    return 0;
}
'''


def section(text, first, after):
    start = text.index(first)
    return text[start:text.index(after, start)]


def build(root, temp, name, patched, caller_root=None, proto="tcp"):
    root = Path(root)
    sock = (root / "server/sock.c").read_text()
    source = PRELUDE
    source += section((root / "server/protocol.def").read_text(), "union tcp_connection\n", "enum d3dkmt_type")
    source += section((root / "server/request.h").read_text(), "static inline void set_reply_data_ptr(", "\n#endif")
    source += section((root / "server/request.c").read_text(), "void *set_reply_data_size(", "static const struct")
    source += section(sock, "static int is_tcp_socket(", "static int addr_compare(")
    source += section(sock, "struct enum_tcp_connection_info\n", "struct enum_udp_endpoint_info\n")
    if caller_root:
        if proto == "udp":
            udp = section(sock, "struct enum_udp_endpoint_info\n", "DECL_HANDLER(get_udp_endpoints)")
            source += udp + section(sock, "DECL_HANDLER(get_udp_endpoints)", "\n}\n") + "\n}\n"
        source += CHECKS.split("static int run(")[0] + CALLER_DEFS[proto] + CALLER_STUBS
        source += section((Path(caller_root) / "include/wine/nsi.h").read_text(),
                          "struct nsi_tcp_conn_key\n", "/* Wine specific ioctl interface */")
        if proto == "tcp":
            source += section((Path(caller_root) / "dlls/nsiproxy.sys/tcp.c").read_text(),
                              "static NTSTATUS tcp_conns_enumerate_all(", "static NTSTATUS tcp_all_enumerate_all(")
        else:
            source += section((Path(caller_root) / "dlls/nsiproxy.sys/udp.c").read_text(),
                              "static NTSTATUS udp_endpoint_enumerate_all(", "static struct module_table udp_tables[]")
        source += CALLER_MAIN
    else:
        source += CHECKS
    c_file = Path(temp, name + ".c")
    binary = Path(temp, name)
    c_file.write_text(source)
    subprocess.run(["cc", "-std=c11", "-g", "-O1", "-Wall", "-Wextra", "-Wno-unused-parameter",
                    "-Wno-unused-function", "-Werror", "-fsanitize=address,undefined", "-fno-sanitize-recover=all"]
                   + (["-DPATCHED"] if patched else []) + ["-o", str(binary), str(c_file)], check=True)
    return binary


def run_caller(temp, server_root, caller_root, name, proto):
    binary = build(server_root, temp, name, True, caller_root, proto)
    output = subprocess.run([str(binary)], capture_output=True, text=True, check=True).stdout
    rows = {}
    for line in output.splitlines():
        name, *fields = line.split(" ")
        rows[name] = dict(field.split("=", 1) for field in fields)
    return rows


def check_caller(temp, patched_root, unpatched_root, proto, defect_case):
    """With the patched handler, the patched caller must return any server status
    other than success and buffer too small, with the count and the caller's
    buffers untouched, and must match the unpatched caller on the other paths."""
    patched = run_caller(temp, patched_root, patched_root, proto + "-caller", proto)
    for name, row in patched.items():
        server = int(row["server"], 16)
        if server in (0, 0xc0000023):
            if row["poisoned"] != "0":
                sys.exit(f"{proto} caller {name}: returned unfilled rows: {row}")
        elif int(row["status"], 16) != server or row["touched"] != "0" or row["count"] != row["in"]:
            sys.exit(f"{proto} caller {name}: server status {row['server']} not returned cleanly: {row}")
    if not any(int(row["server"], 16) == 0xc0000017 and int(row["status"], 16) == 0xc0000017
               for row in patched.values()):
        sys.exit(f"{proto} caller: no allocation failure case reached the caller")
    if unpatched_root:
        original = run_caller(temp, patched_root, unpatched_root, proto + "-caller-original", proto)
        for name, row in patched.items():
            if int(row["server"], 16) in (0, 0xc0000023) and original[name] != row:
                sys.exit(f"{proto} caller {name} differs from the unpatched caller:\n  patched   {row}\n"
                         f"  unpatched {original[name]}")
        # The unpatched caller turns the failed allocation into a successful table
        # of unfilled rows; this confirms the case reproduces the defect.
        row = original[defect_case]
        if int(row["status"], 16) != 0 or row["poisoned"] == "0":
            sys.exit(f"{proto} caller: the unpatched caller did not show the defect: {row}")


def main():
    if len(sys.argv) not in (2, 3):
        sys.exit("usage: tcp-connections-single-sample-check.py PATCHED_ROOT [UNPATCHED_ROOT]")
    with tempfile.TemporaryDirectory() as temp:
        patched = build(sys.argv[1], temp, "patched", True)
        result = subprocess.run([str(patched)], capture_output=True, text=True)
        if result.returncode:
            sys.exit(result.stdout + result.stderr + "patched handler check failed")
        if len(sys.argv) == 3:
            original = build(sys.argv[2], temp, "original", False)
            unpatched = subprocess.run([str(original), "stable"], capture_output=True, text=True, check=True)
            lines = dict(line.split(" ", 1) for line in result.stdout.splitlines())
            for line in unpatched.stdout.splitlines():
                name, rest = line.split(" ", 1)
                if lines[name] != rest:
                    sys.exit(f"{name} differs from the unpatched handler:\n  patched   {lines[name]}\n"
                             f"  unpatched {rest}")
        unpatched_root = sys.argv[2] if len(sys.argv) == 3 else None
        check_caller(temp, sys.argv[1], unpatched_root, "tcp", "alloc_failure")
        check_caller(temp, sys.argv[1], unpatched_root, "udp", "udp_alloc_failure")
    print("tcp connections single sample check passed")


if __name__ == "__main__":
    main()
