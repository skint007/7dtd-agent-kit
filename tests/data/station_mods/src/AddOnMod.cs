// A second mod whose classes inherit from the first mod's, for tests/test_assemblies.py.
// These classes moved from this mod to the first one, as far as the game can tell.
[assembly: System.Runtime.CompilerServices.TypeForwardedTo(typeof(StationMod.AdvancedWorkbench))]
[assembly: System.Runtime.CompilerServices.TypeForwardedTo(typeof(StationMod.Outer))]
namespace AddOnMod
{
    public class IntBench : StationMod.Bench<int> { }
    public class GiantBench : StationMod.AdvancedWorkbench { }
    public class BigStatue : StationMod.Statue { }
    public class InnerBench : StationMod.Outer.Statue { }
    public class Holder { public class Deep { public class Bench : GiantBench { } } }
}
