using System.Text;
using SharpManager;

class Log : IDebugTarget
{
    public void Write(string message) { Console.WriteLine("LOG " + message.TrimEnd('\r', '\n')); }
    public void WriteLine(string message) { Console.WriteLine("LOG " + message); }
    public void ShowException(Exception exception) { Console.WriteLine("LOG EXCEPTION " + exception.Message); }
    public void DebugWrite(string message) { }
    public void DebugWriteLine(string message) { }
}

class Program
{
    static void Main(string[] args)
    {
        var disk = new CE140F(new Log());
        disk.DiskDirectory = args[0];
        string? line;
        while ((line = Console.ReadLine()) != null)
        {
            line = line.Trim();
            if (line.Length == 0) continue;
            if (line == "RESET") { disk.Reset(); continue; }
            var bytes = Convert.FromHexString(line);
            try
            {
                var response = disk.ProcessCommand(bytes);
                Console.WriteLine("REPLY " + Convert.ToHexString(response.Data) + " " + (response.Capture ? 1 : 0));
            }
            catch (Exception ex)
            {
                Console.WriteLine("EXCEPTION " + ex.GetType().Name);
            }
        }
        disk.Reset();
    }
}
