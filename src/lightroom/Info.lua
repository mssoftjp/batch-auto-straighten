return {
  LrSdkVersion = 13.0,
  LrSdkMinimumVersion = 6.0,
  LrToolkitIdentifier = "jp.mssoft.lightroom.batchautostraighten",
  LrPluginName = "Batch Auto Straighten",
  VERSION = { major = 0, minor = 20, revision = 0, display = "0.20.0" },
  LrPluginInfoUrl = "https://github.com/mssoftjp/batch-auto-straighten",
  LrPluginInfoProvider = "PluginInfoProvider.lua",

  LrExportMenuItems = {
    {
      title = "Batch Auto Straighten",
      file = "BatchAutoStraighten.lua",
    },
  },
  LrLibraryMenuItems = {
    {
      title = "Batch Auto Straighten",
      file = "BatchAutoStraighten.lua",
    },
  },
}
