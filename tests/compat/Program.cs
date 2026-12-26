using System.Reflection;
using System.Runtime.CompilerServices;
using System.Text.Json;
using Jellyfin.Plugin.Organizer;
using MediaBrowser.Common.Plugins;
using MediaBrowser.Model.Plugins;
using MediaBrowser.Model.Tasks;
using Microsoft.AspNetCore.Mvc;
using Microsoft.AspNetCore.Authorization;

static void Check(bool ok, string error)
{
    if (!ok) throw new InvalidOperationException(error);
}

var metadata = JsonDocument.Parse(File.ReadAllText("plugin/meta.json")).RootElement;
var host = typeof(IPlugin).Assembly.GetName().Version!;
Check(host.Major == int.Parse(args[0]), $"Unexpected host {host}");
Check(typeof(IScheduledTask).Assembly.GetName().Version!.Major == host.Major, "Mixed host DLLs");
Check(host >= Version.Parse(metadata.GetProperty("targetAbi").GetString()!), "Host below minimum ABI");
var assembly = typeof(Plugin).Assembly;
Check(assembly.GetName().Version!.ToString() == metadata.GetProperty("version").GetString(), "Version mismatch");
Check(typeof(IPlugin).IsAssignableFrom(typeof(Plugin)), "Plugin interface");
// Inspect the static page registration without constructing a live Jellyfin server.
var plugin = (Plugin)RuntimeHelpers.GetUninitializedObject(typeof(Plugin));
Check(plugin.Id == metadata.GetProperty("guid").GetGuid(), "Plugin ID");
var pages = ((IHasWebPages)plugin).GetPages().ToArray();
var settingsPage = pages.Single(p => p.Name == plugin.Name && p.EnableInMainMenu);
using var settingsHtml = new StreamReader(assembly.GetManifestResourceStream(settingsPage.EmbeddedResourcePath)!);
var settingsMarkup = settingsHtml.ReadToEnd();
Check(settingsMarkup.Contains("data-require=\"emby-button,emby-input\""), "Missing Jellyfin page components");
Check(settingsMarkup.Contains("OrganizerConfiguration.js"), "Missing settings script");
Check(settingsMarkup.Contains("OrganizerConfiguration.css"), "Missing settings style");
Check(settingsMarkup.Contains("name=OrganizerReports"), "Missing dashboard link");
Check(settingsMarkup.Contains("organizerApiKey"), "Missing API key setting");
foreach (var resource in new[] { "OrganizerConfiguration.js", "OrganizerConfiguration.css" })
{
    var asset = pages.Single(p => p.Name == resource);
    Check(assembly.GetManifestResourceStream(asset.EmbeddedResourcePath) is not null,
        $"Missing configuration asset {resource}");
}
var page = pages.Single(p => p.Name == "OrganizerReports");
Check(page.EnableInMainMenu, "Dashboard is not available in the main menu");
using var html = new StreamReader(assembly.GetManifestResourceStream(page.EmbeddedResourcePath)!);
Check(html.ReadToEnd().Contains("orgLibrary"), "Missing library selector");
Check(pages.Count(p => p.EnableInMainMenu) == 2, "Expected separate dashboard and settings menu entries");
var tasks = assembly.GetTypes().Where(t => !t.IsAbstract && typeof(IScheduledTask).IsAssignableFrom(t))
    .Select(t => (IScheduledTask)Activator.CreateInstance(t)!).ToArray();
Check(tasks.Select(t => t.Key).Distinct().Count() == 4, "Expected four scheduled tasks");
Check(tasks.All(t => !t.GetDefaultTriggers().Any()), "Unexpected scheduled trigger");
Check(typeof(ReportsController).GetCustomAttribute<AuthorizeAttribute>()?.Policy ==
      MediaBrowser.Common.Api.Policies.RequiresElevation, "Admin policy changed");
var response = (OkObjectResult)new ReportsController().VersionInfo();
Check(JsonSerializer.SerializeToElement(response.Value).GetProperty("version").GetString() ==
      metadata.GetProperty("version").GetString(), "Version endpoint");
Console.WriteLine($"Organizer {assembly.GetName().Version} loaded with Jellyfin {host}");
