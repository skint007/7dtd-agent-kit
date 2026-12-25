// Block classes as mods write them, for tests/test_assemblies.py. Built by build.sh; nothing here runs.
namespace StationMod
{
    public class AdvancedWorkbench : BlockWorkstation { }
    public class BlockMegaBench : AdvancedWorkbench { }          // Class="StationMod.MegaBench, StationMod"
    public class SmokeHouse : BlockCampfire { }
    public class BeeHouse : BlockCollector { }
    public class Statue : Block { }
    public class Shelf<T> : Block { }
    public class BookShelf : Shelf<int> { }                      // a generic parent
    public class Bench<T> : BlockWorkstation { }                 // Class="StationMod.Bench`1[System.Int32], StationMod"
    public class BlockPairBench<A, B> : Bench<B> { }
    public class NestedBench : Crate<string>.Bench<int[]> { }
    public class Crate<T> { public class Bench<U> : BlockPairBench<T, U> { } }
    public class Outer { public class Statue : BlockWorkstation { } }   // nested: not StationMod.Statue
}
public class BlockPlainBench : BlockForge { }                    // no namespace: Class="PlainBench, StationMod"
