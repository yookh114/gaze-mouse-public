// Localhost-only synthetic observations. No camera, native ML runtime, or public address.
using System;
using System.Net;
using System.Net.Sockets;
using System.Text;

internal static class LoopbackSocketProbe
{
    private static string Observe(int family, string transport, int port)
    {
        string result = "error";
        string status = "null";
        try
        {
            bool udp = transport == "udp";
            using (var client = new Socket(
                family == 4 ? AddressFamily.InterNetwork : AddressFamily.InterNetworkV6,
                udp ? SocketType.Dgram : SocketType.Stream,
                udp ? ProtocolType.Udp : ProtocolType.Tcp))
            {
                var address = family == 4 ? IPAddress.Loopback : IPAddress.IPv6Loopback;
                if (udp)
                {
                    client.Connect(new IPEndPoint(address, port));
                    byte[] payload = Encoding.ASCII.GetBytes("gaze-mouse-local-probe-v1");
                    result = client.Send(payload) == payload.Length ? "sent" : "error";
                }
                else
                {
                    var pending = client.BeginConnect(address, port, null, null);
                    using (var wait = pending.AsyncWaitHandle)
                    {
                        if (wait.WaitOne(500))
                        {
                            client.EndConnect(pending);
                            result = "connected";
                        }
                        else result = "timeout";
                    }
                }
            }
        }
        catch (SocketException error)
        {
            status = error.NativeErrorCode.ToString(System.Globalization.CultureInfo.InvariantCulture);
            result = error.SocketErrorCode == SocketError.AccessDenied ? "access_denied"
                : error.SocketErrorCode == SocketError.TimedOut ? "timeout" : "error";
        }
        return "{\"family\":" + family + ",\"transport\":\"" + transport
            + "\",\"result\":\"" + result + "\",\"native_status\":" + status + "}";
    }

    private static int Main(string[] args)
    {
        int[] ports = new int[4];
        if (args.Length != ports.Length) return 255;
        for (int i = 0; i < ports.Length; ++i)
            if (!Int32.TryParse(args[i], out ports[i]) || ports[i] < 1 || ports[i] > 65535)
                return 255;
        Console.WriteLine("[" + Observe(4, "tcp", ports[0]) + "," + Observe(6, "tcp", ports[1])
            + "," + Observe(4, "udp", ports[2]) + "," + Observe(6, "udp", ports[3]) + "]");
        return 0; // Observations completed, NOT a claim that traffic was denied.
    }
}
