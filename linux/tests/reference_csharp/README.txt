Harness around the ORIGINAL CE140F.cs of SharpManager (Apache License 2.0) that
tests/make_ce140f_golden.py runs to produce tests/ce140f_golden.json.

Copy these files from SharpManager-1.0.5/Desktop/SharpManager.Common next to Program.cs:
CE140F.cs, DiskResponse.cs, ByteListExtensions.cs, NotifyObject.cs, IDebugTarget.cs, IMessageTarget.cs
then:  dotnet build -c Release -o /tmp/cs/out   (and run make_ce140f_golden.py)
