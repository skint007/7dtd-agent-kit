// Opaque prop shader for block models (7dtd-agent-kit). `props bundle` writes the shader's name
// below from the project's `shader` setting. Textures are laid out like the game's props:
// colour, normal, and one map with roughness (R), metallic (G) and occlusion (B). The game sets
// _MacroAO on each block model from the sunlight level of its block (0 deep indoors, 1 under
// open sky); it scales the ambient and reflected light so a model indoors is not lit by the sky.
Shader "__PROP_SHADER__"
{
    Properties
    {
        _MainTex ("Colour", 2D) = "white" {}
        [NoScaleOffset] [Normal] _Normal ("Normal", 2D) = "bump" {}
        [NoScaleOffset] _RMOM ("Roughness, metallic, occlusion", 2D) = "white" {}
        _MacroAO ("Block light", Range(0, 1)) = 1
        _IndoorLight ("Ambient left at block light 0", Range(0, 1)) = 0.12
    }
    SubShader
    {
        Tags { "RenderType" = "Opaque" }
        LOD 300

        CGPROGRAM
        #pragma surface surf Standard fullforwardshadows addshadow nolightmap nodynlightmap nodirlightmap nometa
        #pragma target 3.0

        sampler2D _MainTex;
        sampler2D _Normal;
        sampler2D _RMOM;
        half _MacroAO;
        half _IndoorLight;

        struct Input
        {
            float2 uv_MainTex;
        };

        void surf(Input IN, inout SurfaceOutputStandard o)
        {
            fixed4 rmo = tex2D(_RMOM, IN.uv_MainTex);
            o.Albedo = tex2D(_MainTex, IN.uv_MainTex).rgb;
            o.Normal = UnpackNormal(tex2D(_Normal, IN.uv_MainTex));
            o.Smoothness = 1 - rmo.r;
            o.Metallic = rmo.g;
            o.Occlusion = rmo.b * lerp(_IndoorLight, 1, _MacroAO);
        }
        ENDCG
    }
    FallBack Off
}
