# Grok log triage

- **Source**: `examples\sample-player.log`
- **Generated**: 2026-12-05 05:19 UTC
- **Incidents**: 4 unique / 5 occurrences
- **Model**: `grok-4.7` · 1706 prompt + 2109 completion tokens · 44.5s

| # | Type | Count | First seen | Tags |
|---|---|---|---|---|
| i1 | FLAG_BUNDLED_FRAMEWORK | 1 | line 8 | mod-scanner |
| i2 | MissingMethodException | 1 | line 12 | mod-api |
| i3 | HarmonyException | 1 | line 19 | harmony |
| i4 | NullReferenceException | 2 | line 29 | runtime |

## i1 · FLAG_BUNDLED_FRAMEWORK

`line 8 · 1× · mod-scanner`

> FLAG_BUNDLED_FRAMEWORK: Mods/WildeHumanMod/0Harmony.dll

<details><summary>Log excerpt</summary>

```text
[ModLoader] discovered 3 mods in Mods/
[ModLoader] reading manifest for wilde_human_mod v1.0.2
[ModScanner] scanning Mods/WildeHumanMod (v4)
FLAG_BUNDLED_FRAMEWORK: Mods/WildeHumanMod/0Harmony.dll
```

</details>

**Diagnosis** — confidence `high` · category `bundled-framework`

ModScanner flagged 0Harmony.dll as bundled framework in Mods/WildeHumanMod/. The scanner rejects packages containing framework DLLs that the game should provide instead.

Fix:

1. Remove 0Harmony.dll from the mod package
1. Do not bundle Harmony or any framework DLLs

Evidence from the log:

- `FLAG_BUNDLED_FRAMEWORK: Mods/WildeHumanMod/0Harmony.dll`

## i2 · MissingMethodException

`line 12 · 1× · mod-api`

> Method not found: 'Void ModHelper.AddNetworkUpgrade(ModHelper+NetworkUpgrade, System.String, System.String)'.

<details><summary>Log excerpt</summary>

```text
[ModLoader] wilde_human_mod loaded with 1 warning(s)
[ModHook] OnGameLoadedNormal fired
WildeHumanMod.Tech.WildeTechTree:RegisterAll()
MissingMethodException: Method not found: 'Void ModHelper.AddNetworkUpgrade(ModHelper+NetworkUpgrade, System.String, System.String)'.
at (wrapper managed-to-native) System.Reflection.RuntimeMethodInfo.InternalInvoke(...)
at WildeHumanMod.Tech.WildeTechTree.RegisterAll () [0x00012] in <2f1c9a7b8e3d4f60a1b2c3d4e5f60718>:0
at WildeHumanMod.ModEntry.OnGameLoadedNormal () [0x0000a] in <2f1c9a7b8e3d4f60a1b2c3d4e5f60718>:0
UnityEngine.DebugLogHandler:Internal_Log(LogType, LogOption, String, Object)
```

</details>

**Diagnosis** — confidence `high` · category `api-mismatch`

MissingMethodException for ModHelper.AddNetworkUpgrade called from WildeTechTree.RegisterAll during OnGameLoadedNormal. The method signature does not exist in the current ModHelper version.

Fix:

1. Update WildeTechTree.RegisterAll to call the correct current ModHelper method
1. Verify against latest ModHelper API documentation

Evidence from the log:

- `Method not found: 'Void ModHelper.AddNetworkUpgrade(ModHelper+NetworkUpgrade, System.String, System.String)'.`
- `at WildeHumanMod.Tech.WildeTechTree.RegisterAll ()`

## i3 · HarmonyException

`line 19 · 1× · harmony`

> Patching exception in method System.Void WildeHumanMod.Patches.EmployeeLifecyclePatches:Prefix(WildeHumanMod.Employees.EmployeeProfile&)

<details><summary>Log excerpt</summary>

```text
UnityEngine.DebugLogHandler:Internal_Log(LogType, LogOption, String, Object)
[ModLoader] applying Harmony patches for wilde_human_mod
HarmonyException: Patching exception in method System.Void WildeHumanMod.Patches.EmployeeLifecyclePatches:Prefix(WildeHumanMod.Employees.EmployeeProfile&)
at HarmonyLib.PatchFunctions.UpdateWrapper (System.Reflection.MethodBase original, HarmonyLib.PatchInfo patchInfo) [0x000ab] in <4d1f8c0a9b6e4c2d8a7f6e5d4c3b2a19>:0
at HarmonyLib.PatchClassProcessor.PatchWithAttributes (System.Reflection.MethodBase& lastOriginal) [0x0003f] in <4d1f8c0a9b6e4c2d8a7f6e5d4c3b2a19>:0
at HarmonyLib.PatchClassProcessor.Patch () [0x000c7] in <4d1f8c0a9b6e4c2d8a7f6e5d4c3b2a19>:0
at HarmonyLib.Harmony.PatchAll (System.Reflection.Assembly assembly) [0x00007] in <4d1f8c0a9b6e4c2d8a7f6e5d4c3b2a19>:0
UnityEngine.DebugLogHandler:Internal_Log(LogType, LogOption, String, Object)
```

</details>

**Diagnosis** — confidence `high` · category `harmony-failure`

HarmonyException during PatchAll for EmployeeLifecyclePatches.Prefix. The prefix method signature does not match the current target method after game update.

Fix:

1. Update the Prefix method to match current EmployeeProfile signature
1. Recompile and reapply patches after game update

Evidence from the log:

- `Patching exception in method System.Void WildeHumanMod.Patches.EmployeeLifecyclePatches:Prefix(WildeHumanMod.Employees.EmployeeProfile&)`
- `at HarmonyLib.PatchFunctions.UpdateWrapper`

## i4 · NullReferenceException

`line 29 · 2× · runtime`

> Object reference not set to an instance of an object

<details><summary>Log excerpt</summary>

```text
[ModHook] OnGameLoadedNormal -> opening employee handbook
WildeHumanMod.UI.EmployeeHandbookPanel:BuildRows()
NullReferenceException: Object reference not set to an instance of an object
at WildeHumanMod.Operations.WildeDispatchService.GetEmployee (System.Int32 id) [0x00003] in <2f1c9a7b8e3d4f60a1b2c3d4e5f60718>:0
at WildeHumanMod.UI.EmployeeHandbookPanel.BuildRows () [0x0002e] in <2f1c9a7b8e3d4f60a1b2c3d4e5f60718>:0
at WildeHumanMod.UI.EmployeeHandbookPanel.OnEnable () [0x00011] in <2f1c9a7b8e3d4f60a1b2c3d4e5f60718>:0
UnityEngine.EventSystems.ExecuteEvents:Execute(GameObject, BaseEventData, EventFunction`1)
```

</details>

**Diagnosis** — confidence `high` · category `null-reference`

NullReferenceException in WildeDispatchService.GetEmployee called from EmployeeHandbookPanel.BuildRows during OnEnable. The service instance is null when the panel opens after game load.

Fix:

1. Add null check before calling GetEmployee in BuildRows
1. Initialize WildeDispatchService before panel OnEnable

Evidence from the log:

- `Object reference not set to an instance of an object`
- `at WildeHumanMod.Operations.WildeDispatchService.GetEmployee (System.Int32 id)`

---

Generated by [grok-log-triage](https://github.com/) · diagnoses are model output, not ground truth — verify before shipping a fix.
