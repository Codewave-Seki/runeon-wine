#!/usr/bin/env python3
"""Compile the patched local name refresh of wineserver sockets (0230) and check it.

sockaddr_from_unix(), name_lacks_port(), refresh_connected_name(), the
SOCK_CONNECTING case of sock_poll_event() and enum_tcp_connections() are taken
from the patched server/sock.c, union tcp_connection from protocol.def. Stubs
provide the socket structure, the Windows address types, get_unix_fd(), the
kernel TCP state and getsockname(), whose result and failure are scripted and
whose calls are counted. Built with AddressSanitizer and
UndefinedBehaviorSanitizer, it checks that:

- a stored non-zero port is kept without calling getsockname();
- a completed connect (POLLOUT) restores an IPv4 port 0, and an IPv6 one with
  its address and scope id; a failed connect (POLLERR) reads nothing;
- a failed read, a read still giving port 0 and a read of another family keep
  the stored name and length;
- enum_tcp_connections() restores port 0 for a socket the kernel reports as
  ESTABLISHED, while wineserver still has it connecting and after a connect
  that completed with port 0 (once the port is assigned, at a later listing),
  and fills the entry with it; it reads nothing for other kernel states, for
  count-only calls, for UDP sockets and once the port is known;
- remote addresses are never changed.

It does not run Wine, real sockets or the request handlers.
"""
from pathlib import Path
import subprocess
import sys
import tempfile

PRELUDE = r'''
#define _DEFAULT_SOURCE /* glibc: socket types under -std=c11 */
#include <assert.h>
#include <netinet/in.h>
#include <poll.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#define HAVE_STRUCT_SOCKADDR_IN6_SIN6_SCOPE_ID 1
typedef unsigned int process_id_t;
typedef unsigned int MIB_TCP_STATE;
#define MIB_TCP_STATE_SYN_SENT 3
#define MIB_TCP_STATE_ESTAB 5
#define WS_SOCK_STREAM 1
#define WS_SOCK_DGRAM 2
#define WS_AF_UNSPEC 0
#define WS_AF_INET 2
#define WS_AF_INET6 23
#define AFD_POLL_BIT_CONNECT_ERR 8
#define AFD_POLL_BIT_COUNT 13
struct WS_sockaddr { unsigned short sa_family; char sa_data[14]; };
struct WS_in_addr { unsigned int WS_s_addr; };
struct WS_sockaddr_in { short sin_family; unsigned short sin_port; struct WS_in_addr sin_addr; char sin_zero[8]; };
struct WS_in6_addr { unsigned char bytes[16]; };
struct WS_sockaddr_in6
{
    short sin6_family; unsigned short sin6_port; unsigned int sin6_flowinfo;
    struct WS_in6_addr sin6_addr; unsigned int sin6_scope_id;
};
union win_sockaddr { struct WS_sockaddr addr; struct WS_sockaddr_in in; struct WS_sockaddr_in6 in6; };
enum connection_state { SOCK_LISTENING, SOCK_UNCONNECTED, SOCK_CONNECTIONLESS, SOCK_CONNECTING, SOCK_CONNECTED };
struct object_ops { int unused; };
static const struct object_ops sock_ops;
struct object { const struct object_ops *ops; };
struct process { process_id_t id; };
struct sock
{
    struct object obj;
    int type, family, *fd;
    enum connection_state state;
    long long connect_time;
    unsigned int errors[AFD_POLL_BIT_COUNT];
    union win_sockaddr addr, peer_addr;
    int addr_len, peer_addr_len;
};
static long long current_time = 1234;
static int get_unix_fd( int *fd ) { return *fd; }

/* scripted kernel state and getsockname() result */
static MIB_TCP_STATE kernel_state;
static union { struct sockaddr addr; struct sockaddr_in in; struct sockaddr_in6 in6; } kernel_name;
static int fail_name, name_calls;
static MIB_TCP_STATE get_tcp_socket_state( int fd ) { (void)fd; return kernel_state; }
static int stub_getsockname( int fd, struct sockaddr *addr, socklen_t *len )
{
    (void)fd;
    name_calls++;
    if (fail_name) return -1;
    assert( *len >= sizeof(kernel_name) );
    memcpy( addr, &kernel_name, sizeof(kernel_name) );
    return 0;
}
#define getsockname stub_getsockname
'''

CHECKS = r'''
static int sock_fd = 7;

static void set_kernel4( unsigned short port )
{
    memset( &kernel_name, 0, sizeof(kernel_name) );
    kernel_name.in.sin_family = AF_INET;
    kernel_name.in.sin_port = htons( port );
    kernel_name.in.sin_addr.s_addr = htonl( 0x7f000001 );
}

static void set_kernel6( unsigned short port, unsigned int scope )
{
    memset( &kernel_name, 0, sizeof(kernel_name) );
    kernel_name.in6.sin6_family = AF_INET6;
    kernel_name.in6.sin6_port = htons( port );
    kernel_name.in6.sin6_addr.s6_addr[15] = 1;
    kernel_name.in6.sin6_scope_id = scope;
}

/* a connecting TCP socket whose stored name has the given port */
static void init4( struct sock *sock, unsigned short port )
{
    memset( sock, 0, sizeof(*sock) );
    sock->obj.ops = &sock_ops;
    sock->type = WS_SOCK_STREAM;
    sock->family = WS_AF_INET;
    sock->fd = &sock_fd;
    sock->state = SOCK_CONNECTING;
    sock->addr.in.sin_family = WS_AF_INET;
    sock->addr.in.sin_port = htons( port );
    sock->addr_len = 99; /* marks a length the refresh did not write */
    sock->peer_addr.in.sin_family = WS_AF_INET;
    sock->peer_addr.in.sin_port = htons( 5000 );
    sock->peer_addr.in.sin_addr.WS_s_addr = htonl( 0x7f000001 );
    sock->peer_addr_len = sizeof(struct WS_sockaddr_in);
    name_calls = fail_name = 0;
}

static void init6( struct sock *sock, unsigned short port )
{
    init4( sock, port );
    memset( &sock->addr, 0, sizeof(sock->addr) );
    sock->family = WS_AF_INET6;
    sock->addr.in6.sin6_family = WS_AF_INET6;
    sock->addr.in6.sin6_port = htons( port );
    memset( &sock->peer_addr, 0, sizeof(sock->peer_addr) );
    sock->peer_addr.in6.sin6_family = WS_AF_INET6;
    sock->peer_addr.in6.sin6_port = htons( 5001 );
    sock->peer_addr.in6.sin6_addr.bytes[15] = 1;
    sock->peer_addr.in6.sin6_scope_id = 3;
    sock->peer_addr_len = sizeof(struct WS_sockaddr_in6);
}

static void connect_event( struct sock *sock, int event )
{
    switch (sock->state)
    {
CONNECTING_CASE
    default:
        break;
    }
}

static unsigned int list( struct sock *sock, unsigned int max_count, union tcp_connection *conn )
{
    struct process process = { 0x42 };
    struct enum_tcp_connection_info info = { 0, 0, max_count, conn };
    enum_tcp_connections( &process, &sock->obj, &info );
    return info.count;
}

int main( void )
{
    struct sock sock, before;
    union tcp_connection conn;

    /* a stored non-zero port is kept without a read */
    init4( &sock, 1111 );
    set_kernel4( 2222 );
    connect_event( &sock, POLLOUT );
    assert( sock.state == SOCK_CONNECTED && name_calls == 0 );
    assert( sock.addr.in.sin_port == htons( 1111 ) && sock.addr_len == 99 );

    /* IPv4 port 0 is restored when the connect completes */
    init4( &sock, 0 );
    set_kernel4( 2222 );
    connect_event( &sock, POLLOUT );
    assert( sock.state == SOCK_CONNECTED && sock.connect_time == current_time && name_calls == 1 );
    assert( sock.addr.in.sin_family == WS_AF_INET && sock.addr.in.sin_port == htons( 2222 ) );
    assert( sock.addr.in.sin_addr.WS_s_addr == htonl( 0x7f000001 ) );
    assert( sock.addr_len == sizeof(struct WS_sockaddr_in) );
    assert( sock.peer_addr.in.sin_port == htons( 5000 ) );

    /* IPv6 port 0 is restored with its address and scope id */
    init6( &sock, 0 );
    set_kernel6( 3333, 4 );
    connect_event( &sock, POLLOUT );
    assert( name_calls == 1 && sock.addr.in6.sin6_family == WS_AF_INET6 );
    assert( sock.addr.in6.sin6_port == htons( 3333 ) && sock.addr.in6.sin6_scope_id == 4 );
    assert( sock.addr.in6.sin6_addr.bytes[15] == 1 && sock.addr_len == sizeof(struct WS_sockaddr_in6) );
    assert( sock.peer_addr.in6.sin6_port == htons( 5001 ) && sock.peer_addr.in6.sin6_scope_id == 3 );

    /* a failed connect reads nothing */
    init4( &sock, 0 );
    set_kernel4( 2222 );
    connect_event( &sock, POLLOUT | POLLERR );
    assert( sock.state == SOCK_UNCONNECTED && name_calls == 0 && sock.addr.in.sin_port == 0 );

    /* a failed read, a read still giving port 0 and a read of another family keep the name */
    init4( &sock, 0 );
    before = sock;
    fail_name = 1;
    connect_event( &sock, POLLOUT );
    assert( name_calls == 1 && !memcmp( &sock.addr, &before.addr, sizeof(sock.addr) ) && sock.addr_len == 99 );
    init4( &sock, 0 );
    before = sock;
    set_kernel4( 0 );
    connect_event( &sock, POLLOUT );
    assert( name_calls == 1 && !memcmp( &sock.addr, &before.addr, sizeof(sock.addr) ) && sock.addr_len == 99 );
    init4( &sock, 0 );
    before = sock;
    set_kernel6( 3333, 0 );
    connect_event( &sock, POLLOUT );
    assert( name_calls == 1 && !memcmp( &sock.addr, &before.addr, sizeof(sock.addr) ) && sock.addr_len == 99 );

    /* the TCP table restores port 0 of an established socket, before wineserver saw it complete */
    init4( &sock, 0 );
    set_kernel4( 4444 );
    kernel_state = MIB_TCP_STATE_ESTAB;
    memset( &conn, 0xa5, sizeof(conn) );
    assert( list( &sock, 1, &conn ) == 1 && name_calls == 1 );
    assert( conn.ipv4.local_port == htons( 4444 ) && conn.ipv4.local_addr == htonl( 0x7f000001 ) );
    assert( conn.ipv4.remote_port == htons( 5000 ) && conn.ipv4.remote_addr == htonl( 0x7f000001 ) );
    assert( conn.ipv4.state == MIB_TCP_STATE_ESTAB && conn.ipv4.owner == 0x42 );
    assert( sock.addr.in.sin_port == htons( 4444 ) && sock.state == SOCK_CONNECTING );
    assert( sock.peer_addr.in.sin_port == htons( 5000 ) );
    /* once known, the port is not read again */
    assert( list( &sock, 1, &conn ) == 1 && name_calls == 1 && conn.ipv4.local_port == htons( 4444 ) );

    /* a connect that completed with port 0 is restored by the first listing that finds the port */
    init4( &sock, 0 );
    set_kernel4( 0 );
    kernel_state = MIB_TCP_STATE_ESTAB;
    connect_event( &sock, POLLOUT );
    assert( sock.state == SOCK_CONNECTED && name_calls == 1 && sock.addr.in.sin_port == 0 );
    assert( list( &sock, 1, &conn ) == 1 && name_calls == 2 && conn.ipv4.local_port == 0 );
    assert( sock.addr.in.sin_port == 0 && sock.addr_len == 99 );
    set_kernel4( 6666 );
    assert( list( &sock, 1, &conn ) == 1 && name_calls == 3 && conn.ipv4.local_port == htons( 6666 ) );
    assert( sock.addr.in.sin_port == htons( 6666 ) && sock.addr_len == sizeof(struct WS_sockaddr_in) );
    assert( list( &sock, 1, &conn ) == 1 && name_calls == 3 && conn.ipv4.local_port == htons( 6666 ) );

    /* IPv6 in the table */
    init6( &sock, 0 );
    set_kernel6( 5555, 6 );
    assert( list( &sock, 1, &conn ) == 1 && name_calls == 1 );
    assert( conn.ipv6.local_port == htons( 5555 ) && conn.ipv6.local_scope_id == 6 );
    assert( conn.ipv6.remote_port == htons( 5001 ) && conn.ipv6.remote_scope_id == 3 );

    /* other kernel states, count-only calls and UDP sockets read nothing */
    init4( &sock, 0 );
    set_kernel4( 4444 );
    kernel_state = MIB_TCP_STATE_SYN_SENT;
    assert( list( &sock, 1, &conn ) == 1 && name_calls == 0 && conn.ipv4.local_port == 0 );
    kernel_state = MIB_TCP_STATE_ESTAB;
    assert( list( &sock, 0, NULL ) == 1 && name_calls == 0 && sock.addr.in.sin_port == 0 );
    sock.type = WS_SOCK_DGRAM;
    assert( list( &sock, 1, &conn ) == 0 && name_calls == 0 );

    puts( "connected socket name checks passed" );
    return 0;
}
'''


def section(text, first, after):
    start = text.index(first)
    return text[start:text.index(after, start)]


def main():
    if len(sys.argv) != 2:
        sys.exit(f"usage: {sys.argv[0]} PATCHED_ROOT")
    root = Path(sys.argv[1])
    sock = (root / "server/sock.c").read_text()
    poll_event = section(sock, "static void sock_poll_event( struct fd *fd, int event )\n{", "\n}\n")
    source = PRELUDE
    source += section((root / "server/protocol.def").read_text(), "union tcp_connection\n", "enum d3dkmt_type")
    source += section(sock, "union unix_sockaddr\n", "};\n") + "};\n"
    source += section(sock, "static int sockaddr_from_unix(", "\nstatic ") + "\n"
    source += section(sock, "static int name_lacks_port(", "static void sock_poll_event(")
    source += section(sock, "static int is_tcp_socket(", "static int addr_compare(")
    source += section(sock, "struct enum_tcp_connection_info\n", "DECL_HANDLER(get_tcp_connections)")
    source += CHECKS.replace("CONNECTING_CASE", section(poll_event, "    case SOCK_CONNECTING:", "    case SOCK_LISTENING:"))
    with tempfile.TemporaryDirectory() as temp:
        c_file = Path(temp, "check.c")
        binary = Path(temp, "check")
        c_file.write_text(source)
        subprocess.run(["cc", "-std=c11", "-g", "-O1", "-Wall", "-Wextra", "-Wno-unused-parameter",
                        "-Wno-unused-function", "-Werror", "-fsanitize=address,undefined",
                        "-fno-sanitize-recover=all", "-o", str(binary), str(c_file)], check=True)
        subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    main()
