using System;
using System.IO;
using System.Linq;
using System.Text.RegularExpressions;
using System.Diagnostics;
using System.Text.Json;
using System.Threading.Tasks;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;

namespace Jellyfin.Plugin.Organizer;

[ApiController, Route("Organizer/Reports")]
[Authorize(Policy = MediaBrowser.Common.Api.Policies.RequiresElevation)]
[ResponseCache(NoStore = true, Location = ResponseCacheLocation.None)]
public sealed class ReportsController : ControllerBase
{
    private const string Root = "/var/lib/jellyfin/organizer/reports";
    private static volatile string progress = "{}";

    [HttpGet("workspace")]
    public async Task<IActionResult> Workspace()
    {
        string result = await RunAsync("workspace", Array.Empty<string>(), true);
        if (result == null) return StatusCode(500);
        using var data = JsonDocument.Parse(result);
        var summary = JsonSerializer.Deserialize<System.Collections.Generic.Dictionary<string, JsonElement>>(data.RootElement);
        summary["progress"] = JsonSerializer.Deserialize<JsonElement>(progress);
        return Content(JsonSerializer.Serialize(summary), "application/json");
    }

    [HttpGet("version")]
    public IActionResult VersionInfo() => Ok(new { version = typeof(Plugin).Assembly.GetName().Version.ToString() });

    [HttpGet("progress")]
    public IActionResult Progress() => Content(progress, "application/json");
    private static readonly Regex Allowed = new(@"\A(scan|dry-run|cleanup|api-check)-[0-9]{8}T[0-9]{6}Z\.json\z");

    [HttpGet]
    public IActionResult ListReports() => !Directory.Exists(Root) ? Ok(Array.Empty<string>()) : Ok(new DirectoryInfo(Root).EnumerateFiles("*.json")
        .Where(f => Allowed.IsMatch(f.Name) && f.LinkTarget == null)
        .OrderByDescending(f => f.LastWriteTimeUtc).Select(f => f.Name).ToArray());

    [HttpGet("{name}")]
    public IActionResult Report(string name)
    {
        if (!Allowed.IsMatch(name)) return NotFound();
        var file = new FileInfo(Path.Combine(Root, name));
        if (!file.Exists || file.LinkTarget != null) return NotFound();
        return File(file.OpenRead(), "application/json");
    }

    [HttpPost("operation/{operation}")]
    public async Task<IActionResult> Operate(string operation, [FromBody] string[] ids)
    {
        if (operation is not ("autoArm" or "autoCancel" or "journalStatus" or "fastScan" or "fastRestore" or "tracking" or "plan" or "apply" or "history" or "verifyAll" or "verify" or "undo" or "indexing"
            or "copies" or "isolate" or "restore" or "purge" or "advanced" or "versions" or "quality" or "prefer"
            or "episodes" or "shows" or "anime" or "lookup" or "assign" or "migrate"
            or "copyChoice" or "copyCompare" or "copyIsolate" or "copyBatch" or "boxBatch" or "boxMerge" or "boxRestore" or "boxAudit" or "residualMove" or "residualBatch" or "residualRestore" or "quickRename" or "quickMerge" or "quickUndo" or "treePreview" or "treeRun"
            or "filmsPreview" or "filmsRun" or "filmsStatus"
            or "seriesPreview" or "seriesRun" or "seriesStatus"
            or "inspectMedia" or "maintenanceLog" or "isolateMedia" or "recoverMedia" or "archiveReports"
            or "compareMedia" or "isolateTrailer" or "ignoreMedia" or "unignoreMedia" or "preferMedia" or "duplicateMedia"
            or "previewPurge" or "emptyQuarantine" or "reviewVersion" or "discardVersion" or "reportChoices" or "reportBatch")
            || ids == null || ids.Any(id => string.IsNullOrEmpty(id) || id.Length > (operation == "quickRename" ? 200 : 100))
            || ids.Length > (operation is "reportBatch" or "copyBatch" or "boxBatch" or "quickRename" ? 1001 : operation == "migrate" ? 27 : operation is "isolateMedia" or "residualBatch" or "treeRun" or "reportChoices" or "ignoreMedia" or "unignoreMedia" ? 500 : 25))
            return BadRequest();
        if (operation == "quickRename")
        {
            if (ids.Length < 3 || ids.Length % 2 == 0 || !Regex.IsMatch(ids[0], @"\A[a-f0-9]{32}\z")
                || ids.Where((_, i) => i % 2 == 1).Any(id => !Regex.IsMatch(id, @"\A[a-f0-9]{64}\z")))
                return BadRequest();
        }
        else if (operation == "quickMerge")
        {
            if (ids.Length < 3 || ids.Length > 10 || !Regex.IsMatch(ids[0], @"\A[a-f0-9]{32}\z")
                || ids.Skip(1).Any(id => !Regex.IsMatch(id, @"\A[a-f0-9]{64}\z")))
                return BadRequest();
        }
        else if (operation == "lookup" || operation == "assign")
        {
            if (ids.Length != 2 && !(operation=="assign" && ids.Length==3 &&
                ids[2] is "advanced" or "versions" or "anime")) return BadRequest();
        }
        else
        {
            var data = ids.AsEnumerable();
            if (operation == "copyChoice")
            {
                if (ids.Length != 2 || ids[1] is not ("open" or "kept" or "ignored")) return BadRequest();
                data = ids.Take(1);
            }
            if (operation == "migrate")
            {
                if (ids.Length < 3 || ids[0] is not ("advanced" or "versions" or "anime" or "episodes")
                    || (ids[0]=="episodes" ? !Regex.IsMatch(ids[1], @"\A[a-f0-9]{32}\z") : ids[1]!="none"))
                    return BadRequest();
                data = ids.Skip(2);
            }
            if (data.Any(id => !Regex.IsMatch(id, @"\A[a-f0-9]{32,64}\z"))) return BadRequest();
        }
        bool monitor = operation is "indexing" or "tracking" or "journalStatus" or "history" or "autoArm" or "autoCancel";
        if (!monitor && !await OrganizerTask.Gate.WaitAsync(0))
            return Ok(new { error = "Une opération Organizer est en cours." });
        try
        {
            if (!monitor) progress = JsonSerializer.Serialize(new { phase = operation });
            string result = await RunAsync(operation, ids, monitor);
            if (operation == "autoArm") ResumeAutomaticVerification();
            if (result == null) return StatusCode(500);
            return Content(result, "application/json");
        }
        finally
        {
            if (!monitor) {
                progress = "{}";
                OrganizerTask.Gate.Release();
            }
        }
    }

    private const string QueueFile = "/var/lib/jellyfin/organizer/journal-auto.json";
    private static readonly object WorkerLock = new();
    private static Task worker;

    internal static void ResumeAutomaticVerification()
    {
        lock (WorkerLock)
        {
            if (System.IO.File.Exists(QueueFile) && (worker == null || worker.IsCompleted))
                worker = WatchScanAsync();
        }
    }

    private static async Task WatchScanAsync()
    {
        while (true)
        {
            await Task.Delay(TimeSpan.FromSeconds(5)).ConfigureAwait(false);
            lock (WorkerLock)
            {
                if (!System.IO.File.Exists(QueueFile)) { worker = null; return; }
            }
            if (!await OrganizerTask.Gate.WaitAsync(0).ConfigureAwait(false)) continue;
            try
            {
                await RunAsync("autoTick", Array.Empty<string>(), false).ConfigureAwait(false);
            }
            catch (Exception ex) { Console.Error.WriteLine("Organizer journal: " + ex.Message); }
            finally
            {
                progress = "{}";
                OrganizerTask.Gate.Release();
            }
        }
    }

    private static async Task<string> RunAsync(string operation, string[] ids, bool monitor)
    {
        using var child = new Process {
            StartInfo = new ProcessStartInfo("/usr/bin/python3") {
                UseShellExecute = false, RedirectStandardInput = true, RedirectStandardOutput = true,
                ArgumentList = { "-I", "-B", Plugin.Script("batches.py"), operation },
                Environment = {
                    ["ORGANIZER_PROGRESS"] = "1",
                    ["JELLYFIN_API_KEY"] = Plugin.ApiKey
                }
            }
        };
        child.Start();
        await child.StandardInput.WriteAsync(JsonSerializer.Serialize(ids));
        child.StandardInput.Close();
        // Finish the journal even if the browser disconnects.
        string result = "";
        while (await child.StandardOutput.ReadLineAsync() is string line)
        {
            if (line.StartsWith("PROGRESS ", StringComparison.Ordinal))
                { if (!monitor) progress = line.Substring(9); }
            else result = line;
        }
        await child.WaitForExitAsync();
        return child.ExitCode == 0 ? result : null;
    }
}
