using UnityEngine;

// Stand-in for the game's own class of this name, so a prefab can carry the component. Only the
// name and the saved fields matter: in the game the component resolves to the real class in
// Assembly-CSharp, which feeds the block's light level to the renderers as _MacroAO.
public class UpdateLight : MonoBehaviour
{
    public bool IsDynamicObject;
    public float appliedLit = -1f;
}
