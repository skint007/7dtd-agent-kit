#!/bin/sh
# Rebuilds ../StationMod.dll and ../AddOnMod.dll: build.sh "/path/to/7 Days To Die". Needs a .NET SDK.
set -e
here=$(cd "$(dirname "$0")" && pwd)
managed="$1/7DaysToDie_Data/Managed"
[ -d "$managed" ] || managed="$1/7DaysToDieServer_Data/Managed"
work=$(mktemp -d)
for name in StationMod AddOnMod; do
  mkdir "$work/$name"
  cp "$here/$name.cs" "$work/$name/"
  extra=""
  [ $name = AddOnMod ] && extra="<Reference Include=\"StationMod\" HintPath=\"$here/../StationMod.dll\" Private=\"false\" />"
  cat > "$work/$name/$name.csproj" <<X
<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net48</TargetFramework>
    <DebugType>none</DebugType>
    <Deterministic>true</Deterministic>
    <PathMap>$work=/src</PathMap>
    <CopyLocalLockFileAssemblies>false</CopyLocalLockFileAssemblies>
  </PropertyGroup>
  <ItemGroup>
    <PackageReference Include="Microsoft.NETFramework.ReferenceAssemblies" Version="1.0.3" PrivateAssets="all" />
    <Reference Include="Assembly-CSharp" HintPath="$managed/Assembly-CSharp.dll" Private="false" />
    <Reference Include="UnityEngine.CoreModule" HintPath="$managed/UnityEngine.CoreModule.dll" Private="false" />
    $extra
  </ItemGroup>
</Project>
X
  dotnet build -c Release -v q -nologo -o "$work/out" "$work/$name/$name.csproj"
  cp "$work/out/$name.dll" "$here/../$name.dll"
done
echo "built in $work"
