// polynom-bridge: read-only access to the ПОЛИНОМ:MDM materials handbook for kompas-mcp.
//   polynom-bridge probe                       -> storages, whether a password-less session is possible
//   polynom-bridge refs                        -> references and their catalogs
//   polynom-bridge search <text> [limit]       -> elements whose name contains <text> + their properties
// Output: one JSON document on stdout. Errors: {"error": "..."} and exit code 1.
// Security: no password is ever accepted. Only a remembered session (CreateAnonymous) or Windows auth.

using System.Reflection;
using System.Runtime.Loader;
using System.Text.Encodings.Web;
using System.Text.Json;
using Ascon.Polynom.Api;

namespace PolynomBridge;

internal static class Program
{
    static readonly string PolynomRoot = Environment.GetEnvironmentVariable("POLYNOM_INSTALL_PATH")
        ?? @"C:\Program Files\ASCON\KOMPAS-3D v25\Libs\PolynomLib";
    static readonly string[] Probe = { Path.Combine(PolynomRoot, "Bin", "Client", "net8.0"),
                                       Path.Combine(PolynomRoot, "Bin", "Client") };
    static readonly JsonSerializerOptions Json = new() { WriteIndented = true,
        Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping };

    static int Main(string[] args)
    {
        Environment.SetEnvironmentVariable("POLYNOM_INSTALL_PATH", PolynomRoot);
        Environment.SetEnvironmentVariable("PATH", Environment.GetEnvironmentVariable("PATH") + ";" + string.Join(";", Probe));
        AssemblyLoadContext.Default.Resolving += (ctx, name) =>
        {
            foreach (var dir in Probe)
            {
                var p = Path.Combine(dir, name.Name + ".dll");
                if (File.Exists(p)) return ctx.LoadFromAssemblyPath(p);
            }
            return null;
        };
        try
        {
            return Run(args);
        }
        catch (Exception e)
        {
            Emit(new { error = $"{e.GetType().Name}: {e.Message}", inner = e.InnerException?.Message });
            return 1;
        }
    }

    static int Run(string[] args)
    {
        var cmd = args.Length > 0 ? args[0] : "probe";
        switch (cmd)
        {
            case "probe": return Probe_();
            case "refs": return WithSession(Refs);
            case "search":
                var text = args.Length > 1 ? args[1] : "";
                var limit = args.Length > 2 && int.TryParse(args[2], out var l) ? l : 20;
                return WithSession(s => Search(s, text, limit));
            default:
                Emit(new { error = $"unknown command {cmd}" });
                return 2;
        }
    }

    static void Emit(object o) => Console.Out.WriteLine(JsonSerializer.Serialize(o, Json));

    static ISessionDefinition[] Definitions() =>
        SessionFactory.GetSessionDefinitions(SessionFactory.GetServiceConnection()) ?? Array.Empty<ISessionDefinition>();

    static int Probe_()
    {
        var defs = Definitions();
        Emit(new
        {
            storages = defs.Select(d => new
            {
                name = d.DisplayName,
                service = d.ServiceName,
                can_create_anonymous = Safe(() => SessionFactory.CanCreateAnonymous(d)),
            })
        });
        return 0;
    }

    static string Safe(Func<bool> f)
    {
        try { return f() ? "yes" : "no"; } catch (Exception e) { return $"error: {e.Message}"; }
    }

    static ISession Open(out string how)
    {
        var storage = Environment.GetEnvironmentVariable("KOMPAS_MCP_POLYNOM_STORAGE");
        var defs = Definitions();
        var def = (storage is null ? defs.FirstOrDefault() : defs.FirstOrDefault(d => d.DisplayName == storage))
                  ?? throw new InvalidOperationException("no ПОЛИНОМ:MDM storage is registered");
        if (SessionFactory.CanCreateAnonymous(def))
        {
            how = $"remembered session, storage '{def.DisplayName}'";
            return SessionFactory.CreateAnonymous(def, SessionOptions.None, ClientType.Client, true);
        }
        how = $"windows authentication, storage '{def.DisplayName}'";
        return SessionFactory.Create($"Storage={def.DisplayName}", isWindowsAuthorization: true);
    }

    static int WithSession(Func<ISession, object> body)
    {
        var session = Open(out var how);
        try
        {
            Emit(new { session = how, result = body(session) });
            return 0;
        }
        finally
        {
            session.Close(); // releases the licence seat
        }
    }

    static object Refs(ISession s) =>
        s.Objects.AllReferences.Select(r => new { reference = r.Name, catalogs = r.Catalogs.Select(c => c.Name).ToArray() })
            .ToArray();

    static object Search(ISession s, string text, int limit)
    {
        var refs = s.Objects.AllReferences
            .Where(r => r.Name.Contains("атериал", StringComparison.OrdinalIgnoreCase)).ToArray();
        var concept = s.Objects.GetKnownConcept(KnownConceptKind.Element);
        var nameDef = s.Objects.GetKnownPropertyDefinition(KnownPropertyDefinitionKind.Name);
        var cond = s.Objects.CreateSimpleCondition(concept, nameDef, (int)StringCompareOperation.Contains,
            ((IStringPropertyDefinition)nameDef).CreateStringPropertyValueData(text));
        var hits = new List<object>();
        foreach (var r in refs)
        foreach (var c in r.Catalogs)
        {
            foreach (var e in c.Intersect(cond).GetEnumerable<IElement>())
            {
                if (e is null) continue;
                hits.Add(new { reference = r.Name, catalog = c.Name, name = e.Name, properties = Props(e) });
                if (hits.Count >= limit) return new { references = refs.Select(x => x.Name), elements = hits };
            }
        }
        return new { references = refs.Select(x => x.Name), elements = hits };
    }

    static object[] Props(IElement e) =>
        e.GetProperties(PropertyCollectionOptions.OnlyPropertySources).AsEnumerable().Take(60).Select(p =>
        {
            object? v = p.Value switch
            {
                null => null,
                IDoublePropertyValueData d => new { value = d.Value, unit = d.MeasureUnit?.Name },
                IStringPropertyValueData str => str.Value,
                var other => other.ToString(),
            };
            return (object)new { name = p.Definition?.Name, value = v };
        }).ToArray();
}
