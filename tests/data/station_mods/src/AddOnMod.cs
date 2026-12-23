// A second mod whose classes inherit from the first mod's, for tests/test_assemblies.py.
namespace AddOnMod
{
    public class GiantBench : StationMod.AdvancedWorkbench { }
    public class BigStatue : StationMod.Statue { }
    public class InnerBench : StationMod.Outer.Statue { }
    public class Holder { public class Deep { public class Bench : GiantBench { } } }
}
