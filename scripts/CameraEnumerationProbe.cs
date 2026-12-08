// Metadata by default. Optional source creation requires an AppContainer; never start capture.
using System;
using System.Runtime.InteropServices;

internal static class CameraEnumerationProbe
{
    private const int CountBase = 1000;
    private const int SourceCreatedAndShutdown = 2000;
    private const int IsolationGuardRejected = 3000;
    private const uint MaximumDevices = 64;
    private const int SetGuidSlot = 24; // IMFAttributes ABI, including IUnknown's three slots.
    private const int InvalidArgument = unchecked((int)0x80070057);
    private const int UnexpectedResult = unchecked((int)0x8000ffff);

    [DllImport("ole32.dll")] private static extern int CoInitializeEx(IntPtr reserved, uint flags);
    [DllImport("ole32.dll")] private static extern void CoUninitialize();
    [DllImport("mfplat.dll")] private static extern int MFStartup(uint version, uint flags);
    [DllImport("mfplat.dll")] private static extern int MFShutdown();
    [DllImport("mfplat.dll")] private static extern int MFCreateAttributes(out IntPtr attributes, uint size);
    [DllImport("mf.dll")] private static extern int MFEnumDeviceSources(IntPtr attributes, out IntPtr devices, out uint count);
    [DllImport("kernel32.dll")] private static extern IntPtr GetCurrentProcess();
    [DllImport("kernel32.dll")] [return: MarshalAs(UnmanagedType.Bool)] private static extern bool CloseHandle(IntPtr handle);
    [DllImport("advapi32.dll")] [return: MarshalAs(UnmanagedType.Bool)] private static extern bool OpenProcessToken(IntPtr process, uint access, out IntPtr token);
    [DllImport("advapi32.dll")] [return: MarshalAs(UnmanagedType.Bool)] private static extern bool GetTokenInformation(IntPtr token, int kind, out uint value, uint size, out uint required);

    [UnmanagedFunctionPointer(CallingConvention.StdCall)]
    private delegate int SetGuid(IntPtr attributes, ref Guid key, ref Guid value);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)]
    private delegate int ActivateObject(IntPtr activation, ref Guid iid, out IntPtr source);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)]
    private delegate int ShutdownObject(IntPtr activation);

    private static bool IsAppContainer()
    {
        IntPtr token;
        if (!OpenProcessToken(GetCurrentProcess(), 8, out token)) return false;
        try
        {
            uint value, required;
            return GetTokenInformation(token, 29, out value, 4, out required) && required == 4 && value == 1;
        }
        finally { CloseHandle(token); }
    }

    private static int CreateSource(IntPtr activation)
    {
        IntPtr table = Marshal.ReadIntPtr(activation);
        var activate = (ActivateObject)Marshal.GetDelegateForFunctionPointer(
            Marshal.ReadIntPtr(table, 33 * IntPtr.Size), typeof(ActivateObject));
        var shutdown = (ShutdownObject)Marshal.GetDelegateForFunctionPointer(
            Marshal.ReadIntPtr(table, 34 * IntPtr.Size), typeof(ShutdownObject));
        var iid = new Guid("279a808d-aec7-40c8-9c6b-a6b492c78a66");
        IntPtr source = IntPtr.Zero;
        int result = activate(activation, ref iid, out source);
        try
        {
            if (result < 0) return result;
            if (source == IntPtr.Zero) return UnexpectedResult;
            result = shutdown(activation);
            return result < 0 ? result : SourceCreatedAndShutdown;
        }
        finally { if (source != IntPtr.Zero) Marshal.Release(source); }
    }

    private static int Enumerate(string phase)
    {
        int result = CoInitializeEx(IntPtr.Zero, 0);
        if (result < 0) return result;
        try
        {
            result = MFStartup(0x00020070, 1); // MF_VERSION, MFSTARTUP_NOSOCKET.
            if (result < 0) return result;
            try
            {
                if (phase == "--startup") return CountBase;
                IntPtr attributes = IntPtr.Zero, devices = IntPtr.Zero;
                uint count = 0;
                try
                {
                    result = MFCreateAttributes(out attributes, 1);
                    if (result < 0) return result;
                    if (attributes == IntPtr.Zero) return UnexpectedResult;
                    var key = new Guid("c60ac5fe-252a-478f-a0ef-bc8fa5f7cad3");
                    var value = new Guid("8ac3587a-4ae7-42d8-99e0-0a6013eef90f");
                    IntPtr function = Marshal.ReadIntPtr(Marshal.ReadIntPtr(attributes), SetGuidSlot * IntPtr.Size);
                    var set = (SetGuid)Marshal.GetDelegateForFunctionPointer(function, typeof(SetGuid));
                    result = set(attributes, ref key, ref value);
                    if (result < 0) return result;
                    if (phase == "--attributes") return CountBase;
                    result = MFEnumDeviceSources(attributes, out devices, out count);
                    if (result < 0) return result;
                    if (count > MaximumDevices || (count > 0 && devices == IntPtr.Zero)) return UnexpectedResult;
                    if (phase == "--activate-isolated")
                    {
                        // No IMFMediaSource.Start, source reader, or frame access.
                        if (count != 1) return UnexpectedResult;
                        IntPtr device = Marshal.ReadIntPtr(devices);
                        return device == IntPtr.Zero ? UnexpectedResult : CreateSource(device);
                    }
                    return CountBase + (int)count;
                }
                finally
                {
                    if (devices != IntPtr.Zero)
                    {
                        for (uint index = 0; index < Math.Min(count, MaximumDevices); index++)
                        {
                            IntPtr device = Marshal.ReadIntPtr(devices, (int)index * IntPtr.Size);
                            if (device != IntPtr.Zero) Marshal.Release(device);
                        }
                        Marshal.FreeCoTaskMem(devices);
                    }
                    if (attributes != IntPtr.Zero) Marshal.Release(attributes);
                }
            }
            finally { MFShutdown(); }
        }
        finally { CoUninitialize(); }
    }

    private static int Main(string[] arguments)
    {
        if (arguments.Length != 1 || (arguments[0] != "--startup" && arguments[0] != "--attributes" && arguments[0] != "--enumerate" && arguments[0] != "--activate-isolated"))
            return InvalidArgument;
        // Parent verifies the exact package SID and both webcam-only SIDs before resuming.
        if (arguments[0] == "--activate-isolated" && !IsAppContainer()) return IsolationGuardRejected;
        return Enumerate(arguments[0]);
    }
}
