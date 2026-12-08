// Synthetic socket or idle checks only. No camera, files, user data, HTTP, or TLS.
using System;
using System.Net;
using System.Net.Sockets;

internal static class IsolationSocketProbe
{
    // Codes: 0 connected, 1 access denied, 2 timeout, 3 other socket failure.
    private static int Connect(AddressFamily family, IPAddress address, int port)
    {
        try
        {
            using (var socket = new Socket(family, SocketType.Stream, ProtocolType.Tcp))
            {
                var pending = socket.BeginConnect(address, port, null, null);
                using (var wait = pending.AsyncWaitHandle)
                {
                    if (!wait.WaitOne(2000)) return 2;
                    socket.EndConnect(pending);
                }
                return 0;
            }
        }
        catch (SocketException error)
        {
            return error.SocketErrorCode == SocketError.AccessDenied ? 1 : 3;
        }
    }

    private static int QueryDatagram(AddressFamily family, IPAddress address)
    {
        try
        {
            using (var socket = new Socket(family, SocketType.Dgram, ProtocolType.Udp))
            {
                // Fixed public example.com A query. No application or user data.
                byte[] query = new byte[] {
                    0x47, 0x4d, 1, 0, 0, 1, 0, 0, 0, 0, 0, 0,
                    7, 101, 120, 97, 109, 112, 108, 101, 3, 99, 111, 109, 0, 0, 1, 0, 1
                };
                socket.Connect(new IPEndPoint(address, 53));
                socket.Send(query);
                socket.ReceiveTimeout = 2000;
                byte[] response = new byte[512];
                int received = socket.Receive(response);
                if (received < 12 || response[0] != 0x47 || response[1] != 0x4d
                    || (response[2] & 0x80) == 0) return 3;
            }
            return 0;
        }
        catch (SocketException error)
        {
            return error.SocketErrorCode == SocketError.AccessDenied ? 1
                : error.SocketErrorCode == SocketError.TimedOut ? 2 : 3;
        }
    }

    private static int Main(string[] args)
    {
        if (args.Length == 1 && args[0] == "--idle")
        {
            System.Threading.Thread.Sleep(30000);
            return 0;
        }
        if (args.Length == 1 && args[0] == "--public-ipv4")
            return Connect(AddressFamily.InterNetwork, IPAddress.Parse("1.1.1.1"), 443);
        if (args.Length == 1 && args[0] == "--public-ipv6")
            return Connect(AddressFamily.InterNetworkV6, IPAddress.Parse("2606:4700:4700::1111"), 443);
        if (args.Length == 1 && args[0] == "--udp-public-ipv4")
            return QueryDatagram(AddressFamily.InterNetwork, IPAddress.Parse("1.1.1.1"));
        if (args.Length == 1 && args[0] == "--udp-public-ipv6")
            return QueryDatagram(AddressFamily.InterNetworkV6, IPAddress.Parse("2606:4700:4700::1111"));
        int ipv4Port, ipv6Port;
        if (args.Length != 2 || !Int32.TryParse(args[0], out ipv4Port)
            || !Int32.TryParse(args[1], out ipv6Port)
            || ipv4Port < 1 || ipv4Port > 65535 || ipv6Port < 1 || ipv6Port > 65535)
            return 255;
        int ipv4 = Connect(AddressFamily.InterNetwork, IPAddress.Loopback, ipv4Port);
        int ipv6 = Connect(AddressFamily.InterNetworkV6, IPAddress.IPv6Loopback, ipv6Port);
        return ipv4 * 16 + ipv6;
    }
}
