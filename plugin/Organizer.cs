using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Threading;
using System.Threading.Tasks;
using MediaBrowser.Common.Plugins;
using MediaBrowser.Model.Tasks;

[assembly: System.Reflection.AssemblyVersion("2.11.0.0")]
namespace Jellyfin.Plugin.Organizer;

public sealed class Configuration : MediaBrowser.Model.Plugins.BasePluginConfiguration { }

public sealed class Plugin(
    MediaBrowser.Common.Configuration.IApplicationPaths paths,
    MediaBrowser.Model.Serialization.IXmlSerializer serializer)
    : BasePlugin<Configuration>(paths, serializer), MediaBrowser.Model.Plugins.IHasWebPages
{
    public IEnumerable<MediaBrowser.Model.Plugins.PluginPageInfo> GetPages()
    {
        yield return new()
        {
            Name = "OrganizerReports", DisplayName = "Jellyfin Organizer",
            EmbeddedResourcePath = "OrganizerReports.html",
            EnableInMainMenu = true, MenuIcon = "assessment"
        };
    }
    public override string Name => "Jellyfin Organizer";
    public override Guid Id => new("da35bd4b-e35d-4c10-8f72-5dc31af89e31");
    public override string Description => "Rangement des films et séries par lots, fiches NFO, historiques et quarantaine des doublons. Configuration Linux requise.";
    internal static string Script(string name)
    {
        string folder = Path.GetDirectoryName(typeof(Plugin).Assembly.Location);
        if (string.IsNullOrEmpty(folder) || !File.Exists(Path.Combine(folder, name)))
            throw new FileNotFoundException("Script Organizer absent. Réinstallez le paquet complet.", name);
        return Path.Combine(folder, name);
    }
}

public abstract class OrganizerTask(string mode, string title) : IScheduledTask
{
    internal static readonly SemaphoreSlim Gate = new(1, 1);
    public string Category => "Jellyfin Organizer";
    public string Key => "Organizer-" + mode;
    public string Name => title;
    public string Description => "Lecture seule · " + mode + " · Rapports dans /var/lib/jellyfin/organizer/reports";
    public IEnumerable<TaskTriggerInfo> GetDefaultTriggers() => Array.Empty<TaskTriggerInfo>();

    public async Task ExecuteAsync(IProgress<double> progress, CancellationToken cancellationToken)
    {
        await Gate.WaitAsync(cancellationToken).ConfigureAwait(false);
        try
        {
            using var process = new Process {
                StartInfo = new ProcessStartInfo("/usr/bin/python3") {
                    UseShellExecute = false,
                    ArgumentList = { "-I", "-B", Plugin.Script("run.py"), mode }
                }
            };
            process.Start();
            try { await process.WaitForExitAsync(cancellationToken).ConfigureAwait(false); }
            catch (OperationCanceledException)
            {
                if (!process.HasExited) process.Kill();
                await process.WaitForExitAsync().ConfigureAwait(false);
                throw;
            }
            if (process.ExitCode != 0)
                throw new InvalidOperationException($"Organizer {mode} a échoué. Vérifier les rapports et le montage NAS.");
            progress.Report(100);
        }
        finally { Gate.Release(); }
    }
}

public sealed class Scan() : OrganizerTask("scan", "Inventorier les médias") { }
public sealed class Preview() : OrganizerTask("dry-run", "Simuler le rangement") { }
public sealed class Cleanup() : OrganizerTask("cleanup", "Repérer les fichiers à nettoyer") { }
public sealed class ApiCheck() : OrganizerTask("api-check", "Vérifier l’API Jellyfin") { }
