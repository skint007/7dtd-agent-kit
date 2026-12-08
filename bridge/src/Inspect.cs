using System;
using System.Collections;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;
using System.Text.RegularExpressions;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace AgentBridge
{
    /// <summary>
    /// Read members and call methods by path, so an agent can look at any game state without writing a
    /// throwaway console command. Paths start at a type: "GameManager.Instance.World.Players.list[0].position",
    /// "EntityClass.list", "UnityEngine.Time.timeScale". Indexers: [3] for lists/arrays, [key] for dictionaries.
    /// </summary>
    internal static class Inspect
    {
        private const BindingFlags Any = BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.FlattenHierarchy;
        private static readonly Regex Segment = new Regex(@"([^.\[\]]+)|\[([^\]]*)\]");

        public static JToken Get(JObject p)
        {
            string path = (string)p["path"] ?? throw new ArgumentException("missing path");
            int depth = Mathf.Clamp((int?)p["depth"] ?? 1, 0, 4);
            object value = Resolve(path, out _);
            return new JObject { ["path"] = path, ["type"] = value?.GetType().FullName, ["value"] = Dump(value, depth) };
        }

        public static JToken Call(JObject p)
        {
            string path = (string)p["path"] ?? throw new ArgumentException("missing path");
            int cut = path.LastIndexOf('.');
            if (cut < 0)
            {
                throw new ArgumentException("path must be <type or object path>.<MethodName>");
            }
            string methodName = path.Substring(cut + 1);
            object target = Resolve(path.Substring(0, cut), out Type staticType);
            Type type = target?.GetType() ?? staticType;
            JArray args = p["args"] as JArray ?? new JArray();
            var flags = Any | (target == null ? BindingFlags.Static : BindingFlags.Instance | BindingFlags.Static);
            var candidates = type.GetMethods(flags).Where(m => m.Name == methodName && m.GetParameters().Length >= args.Count
                && m.GetParameters().Skip(args.Count).All(pa => pa.IsOptional)).ToList();
            if (candidates.Count == 0)
            {
                throw new ArgumentException($"{type.FullName} has no method {methodName} taking {args.Count} arguments");
            }
            Exception last = null;
            foreach (MethodInfo m in candidates.OrderBy(m => m.GetParameters().Length))
            {
                ParameterInfo[] ps = m.GetParameters();
                object[] values = new object[ps.Length];
                try
                {
                    for (int i = 0; i < ps.Length; i++)
                    {
                        values[i] = i < args.Count ? Convert(args[i], ps[i].ParameterType) : ps[i].DefaultValue;
                    }
                }
                catch (Exception e)
                {
                    last = e;
                    continue;
                }
                object result = m.Invoke(m.IsStatic ? null : target, values);
                return new JObject
                {
                    ["method"] = $"{m.DeclaringType?.Name}.{m.Name}({string.Join(", ", ps.Select(x => x.ParameterType.Name))})",
                    ["result"] = Dump(result, Mathf.Clamp((int?)p["depth"] ?? 1, 0, 4)),
                };
            }
            throw new ArgumentException($"could not convert arguments for {methodName}: {last?.Message}");
        }

        private static object Convert(JToken t, Type type)
        {
            if (type == typeof(Vector3) || type == typeof(Vector3i))
            {
                Vector3 v = Rpc.ParseVec(t);
                return type == typeof(Vector3) ? (object)v : new Vector3i((int)v.x, (int)v.y, (int)v.z);
            }
            if (type.IsEnum && t.Type == JTokenType.String)
            {
                return Enum.Parse(type, (string)t, true);
            }
            return t.ToObject(type);
        }

        public static object Resolve(string path, out Type staticType)
        {
            var parts = Segment.Matches(path).Cast<Match>().ToList();
            if (parts.Count == 0)
            {
                throw new ArgumentException("empty path");
            }
            // Longest leading run of names that is a type.
            int used = 0;
            staticType = null;
            for (int n = parts.TakeWhile(m => m.Groups[1].Success).Count(); n >= 1 && staticType == null; n--)
            {
                string name = string.Join(".", parts.Take(n).Select(m => m.Groups[1].Value));
                staticType = FindType(name);
                if (staticType != null)
                {
                    used = n;
                }
            }
            if (staticType == null)
            {
                throw new ArgumentException($"no type found at the start of '{path}' (use a type name like GameManager or UnityEngine.Time)");
            }
            object cur = null;
            Type curType = staticType;
            foreach (Match m in parts.Skip(used))
            {
                if (m.Groups[1].Success)
                {
                    string member = m.Groups[1].Value;
                    BindingFlags f = Any | (cur == null ? BindingFlags.Static : BindingFlags.Instance | BindingFlags.Static);
                    FieldInfo fi = curType.GetField(member, f);
                    if (fi != null)
                    {
                        cur = fi.GetValue(fi.IsStatic ? null : cur);
                    }
                    else
                    {
                        PropertyInfo pi = curType.GetProperty(member, f);
                        if (pi == null || pi.GetIndexParameters().Length > 0)
                        {
                            throw new ArgumentException($"{curType.FullName} has no field or property '{member}'");
                        }
                        cur = pi.GetValue(pi.GetGetMethod(true).IsStatic ? null : cur);
                    }
                }
                else
                {
                    string key = m.Groups[2].Value;
                    if (cur is IList list && int.TryParse(key, out int i))
                    {
                        cur = list[i];
                    }
                    else if (cur is IDictionary dict)
                    {
                        object k = key;
                        Type kt = dict.GetType().IsGenericType ? dict.GetType().GetGenericArguments()[0] : typeof(string);
                        if (kt != typeof(string))
                        {
                            k = System.Convert.ChangeType(key, kt);
                        }
                        cur = dict[k];
                    }
                    else
                    {
                        PropertyInfo idx = cur?.GetType().GetProperty("Item");
                        if (idx == null)
                        {
                            throw new ArgumentException($"can't index a {cur?.GetType().Name ?? "null"}");
                        }
                        Type it = idx.GetIndexParameters()[0].ParameterType;
                        cur = idx.GetValue(cur, new[] { System.Convert.ChangeType(key, it) });
                    }
                }
                if (cur == null)
                {
                    return null;
                }
                curType = cur.GetType();
            }
            if (cur != null)
            {
                staticType = null;
            }
            return cur;
        }

        private static readonly Dictionary<string, Type> typeCache = new Dictionary<string, Type>();

        private static Type FindType(string name)
        {
            if (typeCache.TryGetValue(name, out Type t))
            {
                return t;
            }
            Assembly game = typeof(GameManager).Assembly;
            t = game.GetType(name);
            if (t == null)
            {
                foreach (Assembly a in AppDomain.CurrentDomain.GetAssemblies())
                {
                    try
                    {
                        t = a.GetType(name);
                    }
                    catch (Exception)
                    {
                        t = null;
                    }
                    if (t != null)
                    {
                        break;
                    }
                }
            }
            typeCache[name] = t;
            return t;
        }

        public static JToken Dump(object v, int depth)
        {
            switch (v)
            {
                case null:
                    return JValue.CreateNull();
                case string s:
                    return s;
                case bool _:
                case int _:
                case long _:
                case uint _:
                case ulong _:
                case short _:
                case ushort _:
                case byte _:
                case sbyte _:
                case float _:
                case double _:
                case decimal _:
                    return JToken.FromObject(v);
                case Enum e:
                    return e.ToString();
                case Vector3 v3:
                    return Rpc.Vec(v3);
                case Vector3i v3i:
                    return Rpc.Vec(v3i);
                case UnityEngine.Object uo when uo == null:
                    return "(destroyed Unity object)";
            }
            Type type = v.GetType();
            if (v is IDictionary dict)
            {
                var o = new JObject { ["_count"] = dict.Count };
                if (depth <= 0)
                {
                    return o;
                }
                int n = 0;
                foreach (DictionaryEntry kv in dict)
                {
                    if (n++ >= 50)
                    {
                        o["_truncated"] = true;
                        break;
                    }
                    o[kv.Key?.ToString() ?? "null"] = Dump(kv.Value, depth - 1);
                }
                return o;
            }
            if (v is IEnumerable seq)
            {
                var arr = new JArray();
                int n = 0, total = 0;
                foreach (object item in seq)
                {
                    total++;
                    if (n < 50)
                    {
                        arr.Add(depth > 0 ? Dump(item, depth - 1) : (JToken)Short(item));
                        n++;
                    }
                }
                return total > 50 ? new JObject { ["_count"] = total, ["first_50"] = arr } : (JToken)arr;
            }
            if (depth <= 0)
            {
                return Short(v);
            }
            var obj = new JObject { ["_type"] = type.Name };
            foreach (FieldInfo f in type.GetFields(BindingFlags.Public | BindingFlags.Instance).Take(80))
            {
                obj[f.Name] = Safe(() => Dump(f.GetValue(v), depth - 1));
            }
            foreach (PropertyInfo pi in type.GetProperties(BindingFlags.Public | BindingFlags.Instance).Where(x => x.CanRead && x.GetIndexParameters().Length == 0).Take(40))
            {
                if (obj[pi.Name] == null)
                {
                    obj[pi.Name] = Safe(() => Dump(pi.GetValue(v), depth - 1));
                }
            }
            return obj;
        }

        private static string Short(object v)
        {
            if (v == null)
            {
                return "null";
            }
            if (v is Entity e)
            {
                return $"{e.GetType().Name} #{e.entityId}";
            }
            string s = v.ToString();
            return s.Length > 200 ? s.Substring(0, 200) + "..." : s;
        }

        private static JToken Safe(Func<JToken> f)
        {
            try
            {
                return f();
            }
            catch (Exception e)
            {
                return "(error: " + (e.InnerException ?? e).GetType().Name + ")";
            }
        }
    }
}
