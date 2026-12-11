using System;
using System.Collections.Generic;
using System.IO;
using UnityEditor;
using UnityEngine;
using UnityEngine.Rendering;

/// <summary>
/// Turns baked models into block-model prefabs and packs them into one asset bundle. Written by
/// 7dtd-agent-kit (`7dtd-kit props bundle` runs it); edit the kit's copy, not this one.
///
///   Unity -batchmode -quit -projectPath . -buildTarget Win64 -executeMethod PropBundle.Build
///         -propSource &lt;bakes&gt; -propOut &lt;bundle file&gt; -propBundle &lt;name&gt; -propShader &lt;shader&gt;
///         [-propModels &lt;a,b,...&gt;]
///
/// -propBundle is the bundle's own name; two bundles the game loads at once must have different
/// names. -propShader names the prop shader in Assets/Shaders. -propModels packs only those models;
/// without it every bake in &lt;bakes&gt; goes in. &lt;bakes&gt; has one folder per machine, as make.py writes them: &lt;name&gt;.cgm (mesh and collider
/// boxes, already in Unity space) and &lt;name&gt;_color/_normal/_rough/_metal/_ao.png.
/// </summary>
public static class PropBundle
{
    private const string Root = "Assets/Props";
    private const int BlockLayer = 16; // TerrainCollision, what the game's own prop prefabs sit on
    private const string BlockTag = "T_Block";

    public static void Build()
    {
        try
        {
            Run();
        }
        catch (Exception e)
        {
            Debug.LogError("PROP_BUILD_FAILED " + e);
            EditorApplication.Exit(1);
        }
    }

    private static void Run()
    {
        string source = Path.GetFullPath(Arg("-propSource"));
        string outFile = Path.GetFullPath(Arg("-propOut"));
        string bundleName = Arg("-propBundle");
        string shaderName = Arg("-propShader");
        string only = OptArg("-propModels");
        var wanted = only == null ? null : new HashSet<string>(only.Split(new[] { ',' }, StringSplitOptions.RemoveEmptyEntries));
        Settings();

        if (AssetDatabase.IsValidFolder(Root))
        {
            AssetDatabase.DeleteAsset(Root);
        }

        AssetDatabase.CreateFolder("Assets", "Props");

        var names = new List<string>();
        foreach (string dir in Directory.GetDirectories(source))
        {
            string name = Path.GetFileName(dir);
            if (wanted != null && !wanted.Contains(name))
            {
                continue;
            }

            if (File.Exists(Path.Combine(dir, name + ".cgm")))
            {
                names.Add(name);
            }
        }

        names.Sort(StringComparer.Ordinal);
        if (names.Count == 0)
        {
            throw new InvalidOperationException("no models found in " + source);
        }

        if (wanted != null && names.Count != wanted.Count)
        {
            wanted.ExceptWith(names);
            throw new InvalidOperationException("no bake in " + source + " for: " + string.Join(", ", wanted));
        }

        // Textures first, in one import pass (PropTextures below sets how each is compressed).
        foreach (string name in names)
        {
            string src = Path.Combine(source, name);
            string dst = Root + "/" + name;
            AssetDatabase.CreateFolder(Root, name);
            File.Copy(Path.Combine(src, name + "_color.png"), dst + "/" + name + "_d.png");
            File.Copy(Path.Combine(src, name + "_normal.png"), dst + "/" + name + "_n.png");
            File.WriteAllBytes(dst + "/" + name + "_rmo.png", PackRmo(src, name));
        }

        AssetDatabase.Refresh(ImportAssetOptions.ForceSynchronousImport);

        Shader shader = Shader.Find(shaderName);
        if (shader == null)
        {
            throw new InvalidOperationException("shader " + shaderName + " not found");
        }

        var prefabs = new List<string>();
        foreach (string name in names)
        {
            prefabs.Add(MakePrefab(Path.Combine(source, name, name + ".cgm"), Root + "/" + name, name, shader));
        }

        AssetDatabase.SaveAssets();

        string stage = Path.GetFullPath("Bundles");
        Directory.CreateDirectory(stage);
        var build = new AssetBundleBuild { assetBundleName = bundleName, assetNames = prefabs.ToArray() };
        AssetBundleManifest manifest = BuildPipeline.BuildAssetBundles(
            stage,
            new[] { build },
            BuildAssetBundleOptions.ChunkBasedCompression | BuildAssetBundleOptions.StrictMode,
            BuildTarget.StandaloneWindows64);
        if (manifest == null)
        {
            throw new InvalidOperationException("the bundle build failed");
        }

        Directory.CreateDirectory(Path.GetDirectoryName(outFile));
        File.Copy(Path.Combine(stage, bundleName), outFile, true);
        Debug.Log("PROP_BUILD_OK " + names.Count + " prefabs, " + new FileInfo(outFile).Length + " bytes -> " + outFile);
    }

    // The game runs in linear colour on Direct3D 11. Vulkan and OpenGL shader variants go in as
    // well, so the same bundle draws on a native Linux client.
    private static void Settings()
    {
        PlayerSettings.colorSpace = ColorSpace.Linear;
        PlayerSettings.SetUseDefaultGraphicsAPIs(BuildTarget.StandaloneWindows64, false);
        PlayerSettings.SetGraphicsAPIs(
            BuildTarget.StandaloneWindows64,
            new[] { GraphicsDeviceType.Direct3D11, GraphicsDeviceType.Vulkan, GraphicsDeviceType.OpenGLCore });

        // No scene is built with the bundle, so "automatic" stripping would drop every fog variant.
        var graphics = new SerializedObject(AssetDatabase.LoadAllAssetsAtPath("ProjectSettings/GraphicsSettings.asset")[0]);
        graphics.FindProperty("m_FogStripping").intValue = 1;
        graphics.FindProperty("m_FogKeepLinear").boolValue = true;
        graphics.FindProperty("m_FogKeepExp").boolValue = true;
        graphics.FindProperty("m_FogKeepExp2").boolValue = true;
        graphics.ApplyModifiedPropertiesWithoutUndo();
        AssetDatabase.SaveAssets();
    }

    private static string OptArg(string key)
    {
        string[] args = Environment.GetCommandLineArgs();
        int at = Array.IndexOf(args, key);
        if (at < 0)
        {
            return null;
        }
        if (at + 1 >= args.Length || args[at + 1].StartsWith("-"))
        {
            throw new ArgumentException(key + " needs a value");
        }
        return args[at + 1];
    }

    private static string Arg(string key)
    {
        string[] args = Environment.GetCommandLineArgs();
        int at = Array.IndexOf(args, key);
        if (at < 0 || at + 1 >= args.Length)
        {
            throw new ArgumentException("missing " + key + " <value>");
        }

        return args[at + 1];
    }

    // Roughness, metallic and occlusion bakes into the red, green and blue of one image.
    private static byte[] PackRmo(string dir, string name)
    {
        Color32[] rough = Pixels(Path.Combine(dir, name + "_rough.png"), out int width, out int height);
        Color32[] metal = Pixels(Path.Combine(dir, name + "_metal.png"), out int w2, out int h2);
        Color32[] ao = Pixels(Path.Combine(dir, name + "_ao.png"), out int w3, out int h3);
        if (w2 != width || w3 != width || h2 != height || h3 != height)
        {
            throw new InvalidDataException(name + ": the roughness, metallic and occlusion bakes differ in size");
        }

        var packed = new Color32[rough.Length];
        for (int i = 0; i < packed.Length; i++)
        {
            packed[i] = new Color32(rough[i].r, metal[i].r, ao[i].r, 255);
        }

        var texture = new Texture2D(width, height, TextureFormat.RGB24, false, true);
        texture.SetPixels32(packed);
        byte[] png = texture.EncodeToPNG();
        UnityEngine.Object.DestroyImmediate(texture);
        return png;
    }

    private static Color32[] Pixels(string path, out int width, out int height)
    {
        var texture = new Texture2D(2, 2, TextureFormat.RGBA32, false, true);
        if (!texture.LoadImage(File.ReadAllBytes(path)))
        {
            throw new InvalidDataException("cannot read " + path);
        }

        width = texture.width;
        height = texture.height;
        Color32[] pixels = texture.GetPixels32();
        UnityEngine.Object.DestroyImmediate(texture);
        return pixels;
    }

    private static string MakePrefab(string cgmPath, string folder, string name, Shader shader)
    {
        var go = new GameObject(name) { layer = BlockLayer, tag = BlockTag };
        Mesh mesh;
        using (var reader = new BinaryReader(File.OpenRead(cgmPath)))
        {
            if (new string(reader.ReadChars(4)) != "CGM1")
            {
                throw new InvalidDataException(cgmPath + " is not a CGM1 file");
            }

            int vertexCount = reader.ReadInt32();
            int indexCount = reader.ReadInt32();
            int boxCount = reader.ReadInt32();
            var positions = new Vector3[vertexCount];
            var normals = new Vector3[vertexCount];
            var tangents = new Vector4[vertexCount];
            var uvs = new Vector2[vertexCount];
            for (int i = 0; i < vertexCount; i++)
            {
                positions[i] = new Vector3(reader.ReadSingle(), reader.ReadSingle(), reader.ReadSingle());
                normals[i] = new Vector3(reader.ReadSingle(), reader.ReadSingle(), reader.ReadSingle());
                tangents[i] = new Vector4(reader.ReadSingle(), reader.ReadSingle(), reader.ReadSingle(), reader.ReadSingle());
                uvs[i] = new Vector2(reader.ReadSingle(), reader.ReadSingle());
            }

            var indices = new int[indexCount];
            for (int i = 0; i < indexCount; i++)
            {
                indices[i] = reader.ReadInt32();
            }

            mesh = new Mesh { name = name };
            if (vertexCount > 65535)
            {
                mesh.indexFormat = IndexFormat.UInt32;
            }

            mesh.vertices = positions;
            mesh.normals = normals;
            mesh.tangents = tangents;
            mesh.uv = uvs;
            mesh.triangles = indices;
            mesh.RecalculateBounds();

            // A single box goes on the root, where the game also reads it as the block's bounds.
            // Several boxes (an L-shaped model) each get a child of their own, which points back
            // at the root.
            for (int i = 0; i < boxCount; i++)
            {
                var center = new Vector3(reader.ReadSingle(), reader.ReadSingle(), reader.ReadSingle());
                var size = new Vector3(reader.ReadSingle(), reader.ReadSingle(), reader.ReadSingle());
                GameObject owner = go;
                if (boxCount > 1)
                {
                    owner = new GameObject("collider" + i) { layer = BlockLayer, tag = BlockTag };
                    owner.transform.SetParent(go.transform, false);
                    // The game finds the block behind a hit collider through this reference.
                    owner.AddComponent<RootTransformRefParent>().RootTransform = go.transform;
                }

                BoxCollider box = owner.AddComponent<BoxCollider>();
                box.center = center;
                box.size = size;
            }
        }

        MeshUtility.Optimize(mesh);
        AssetDatabase.CreateAsset(mesh, folder + "/" + name + "_mesh.asset");

        var material = new Material(shader) { name = name };
        material.SetTexture("_MainTex", Texture(folder + "/" + name + "_d.png"));
        material.SetTexture("_Normal", Texture(folder + "/" + name + "_n.png"));
        material.SetTexture("_RMOM", Texture(folder + "/" + name + "_rmo.png"));
        AssetDatabase.CreateAsset(material, folder + "/" + name + ".mat");

        go.AddComponent<MeshFilter>().sharedMesh = mesh;
        MeshRenderer renderer = go.AddComponent<MeshRenderer>();
        renderer.sharedMaterial = material;

        // One level of detail that drops the model when it is small on screen. The game rewrites
        // the distance from the model's size (BlockShapeModelEntity.PoolCreateCallBack).
        LODGroup lods = go.AddComponent<LODGroup>();
        lods.SetLODs(new[] { new LOD(0.03f, new Renderer[] { renderer }) });
        lods.RecalculateBounds();

        go.AddComponent<UpdateLightOnAllMaterials>();

        string path = folder + "/" + name + ".prefab";
        PrefabUtility.SaveAsPrefabAsset(go, path, out bool saved);
        UnityEngine.Object.DestroyImmediate(go);
        if (!saved)
        {
            throw new InvalidOperationException("could not save " + path);
        }

        return path;
    }

    private static Texture2D Texture(string path)
    {
        Texture2D texture = AssetDatabase.LoadAssetAtPath<Texture2D>(path);
        if (texture == null)
        {
            throw new FileNotFoundException("texture was not imported", path);
        }

        return texture;
    }
}

/// <summary>How the model textures are compressed, picked by the end of the file name.</summary>
public class PropTextures : AssetPostprocessor
{
    private void OnPreprocessTexture()
    {
        if (!assetPath.StartsWith("Assets/Props/", StringComparison.Ordinal))
        {
            return;
        }

        var importer = (TextureImporter)assetImporter;
        string name = Path.GetFileNameWithoutExtension(assetPath);
        importer.mipmapEnabled = true;
        importer.anisoLevel = 4;
        importer.isReadable = false;
        importer.npotScale = TextureImporterNPOTScale.None;
        importer.alphaSource = TextureImporterAlphaSource.None;

        var standalone = new TextureImporterPlatformSettings
        {
            name = "Standalone",
            overridden = true,
            maxTextureSize = 4096,
            compressionQuality = 100,
        };
        if (name.EndsWith("_n", StringComparison.Ordinal))
        {
            importer.textureType = TextureImporterType.NormalMap;
            standalone.format = TextureImporterFormat.BC5;
        }
        else if (name.EndsWith("_rmo", StringComparison.Ordinal))
        {
            importer.sRGBTexture = false;
            standalone.format = TextureImporterFormat.BC7;
        }
        else
        {
            importer.sRGBTexture = true;
            importer.mipmapFilter = TextureImporterMipFilter.KaiserFilter;
            standalone.format = TextureImporterFormat.DXT1;
        }

        importer.SetPlatformTextureSettings(standalone);
    }
}
