// x64 host for Neware's CaiLang.dll expression compiler, mirroring
// Common.ExpressionFile.Complit (BTS client). Local only: no network, no install writes.
// CaiLang.dll logs into <host exe dir>\LogData, so the exe and a copy of the DLL live in
// vendor/cailang/ (git-ignored), never in the Neware install.
// stdin: one expression per line. stdout per line: "OK <hex>" | "ERR <code> <line> <col> <msg>".
using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;

static class CaiLangHost {
    [DllImport("CaiLang.dll", CallingConvention = CallingConvention.Cdecl)]
    static extern bool CompressCaiLang(byte[] pIn, int nIn, byte[] pOut, int nOutBuf, ref int nOut,
        ref int nErr, ref int nLine, ref int nCol, byte[] pErr, ref int nErrLen, int nMaxAdd);

    static string Compile(string expr) {
        byte[] input = Encoding.Default.GetBytes(expr);
        byte[] output = new byte[4096];
        byte[] err = new byte[1024];
        int nOut = 0, code = 0, line = 0, col = 0, errLen = 1024;
        if (CompressCaiLang(input, input.Length, output, output.Length, ref nOut, ref code, ref line, ref col, err, ref errLen, 0))
            return "OK " + BitConverter.ToString(output, 0, nOut).Replace("-", "");
        return "ERR " + code + " " + line + " " + col + " " + Encoding.Default.GetString(err).TrimEnd('\0').Replace("\n", " ");
    }

    static int Main() {
        Directory.CreateDirectory(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "LogData"));
        string l;
        while ((l = Console.In.ReadLine()) != null) {
            if (l.Length == 0) continue;
            Console.Out.WriteLine(Compile(l));
            Console.Out.Flush();
        }
        return 0;
    }
}
