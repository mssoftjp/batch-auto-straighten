-- Own Lightroom selection/module checks, crop-tool readiness and save readback.
local LrApplicationView = import "LrApplicationView"
local LrDate = import "LrDate"
local LrDevelopController = import "LrDevelopController"
local LrTasks = import "LrTasks"
local HorizonMath = dofile(_PLUGIN.path .. "/HorizonMath.lua")

local M = {}
M.timing = {library=8, develop=8, readback=5, stable=0.25, retryDelay=0.35, retryMargin=1}
local Timing = M.timing
M.MAX_WRITE_ATTEMPTS = 4

local function samePhotoSeq(a, b)
  if a == nil or b == nil then
    return a == b
  end
  if #a ~= #b then
    return false
  end
  for i = 1, #a do
    if a[i] ~= b[i] then
      return false
    end
  end
  return true
end

function M.waitUntil(timeoutSec, predicate)
  local deadline = LrDate.currentTime() + timeoutSec
  while LrDate.currentTime() < deadline do
    if predicate() then
      return true
    end
    LrTasks.sleep(0.05)
  end
  return false
end

function M.stillIsolated(catalog, photo)
  if catalog:getTargetPhoto() ~= photo then
    return false
  end
  local selected = catalog:getTargetPhotos() or {}
  return #selected == 1 and selected[1] == photo
end

function M.selectionIs(catalog, active, selected)
  return catalog:getTargetPhoto() == active and samePhotoSeq(catalog:getTargetPhotos(), selected)
end

function M.currentModule()
  return LrApplicationView.getCurrentModuleName()
end

function M.readStraighten()
  local ok, value = LrTasks.pcall(function()
    return LrDevelopController.getValue("straightenAngle")
  end)
  if not ok then
    return nil
  end
  return value
end

local function readSelectedTool()
  local ok, value = LrTasks.pcall(function()
    return LrDevelopController.getSelectedTool()
  end)
  if not ok then
    return nil
  end
  return value
end

function M.libraryOwned(catalog, photo)
  return M.currentModule() == "library" and M.stillIsolated(catalog, photo)
end

local function developOwned(catalog, photo)
  return M.currentModule() == "develop" and M.stillIsolated(catalog, photo)
end

function M.developCropOwned(catalog, photo)
  return developOwned(catalog, photo) and readSelectedTool() == "crop"
end

function M.isolateInLibrary(catalog, photo, priorActive, priorSelected, onSelect)
  -- Finish leaving Develop on the previous photo before loading the next one.
  -- Selecting a follower in Develop starts a second develop-load transition
  -- immediately before the library switch and its settings conflict check.
  if M.currentModule() ~= "library" then
    LrApplicationView.switchToModule("library")
  end
  if M.currentModule() ~= "library" or not M.selectionIs(catalog, priorActive, priorSelected) then
    return false
  end
  if onSelect then onSelect(photo) end
  catalog:setSelectedPhotos(photo, { photo })
  return M.waitUntil(Timing.library, function()
    return M.libraryOwned(catalog, photo)
  end)
end

-- Load the isolated photo in Develop for a read-only settings check. Unlike
-- enterDevelopCrop, this waits for neither Straighten nor the Crop tool.
function M.enterDevelop(catalog, photo)
  if M.currentModule() ~= "develop" then
    LrApplicationView.switchToModule("develop")
  end
  return M.waitUntil(Timing.develop, function()
    return developOwned(catalog, photo)
  end)
end

-- Lightroom crops before it mirrors a photo, so the same angle turns a
-- mirrored photo the other way on screen. The slider still shows -CropAngle.
local MIRRORED = {BA=true, CB=true, DC=true, AD=true}
function M.mirrored(settings)
  return MIRRORED[settings.orientation] == true
end

-- The angle a correction starts from. Develop's Straighten slider can still
-- show the previously loaded photo, so use the catalog angle, which
-- enterDevelopCrop has already seen the slider agree with.
function M.startAngle(photo)
  return -(M.snapshotDevelop(photo).CropAngle or 0)
end

local function sliderShowsPhoto(photo)
  local ui = M.readStraighten()
  if not HorizonMath.isFiniteNumber(ui) then return false end
  return math.abs(ui + (M.snapshotDevelop(photo).CropAngle or 0)) <= HorizonMath.VALUE_EPS
end

-- Returns ready, whether the slider first had to catch up with the photo, and
-- whether the Crop tool had to be selected.
function M.enterDevelopCrop(catalog, photo)
  if M.currentModule() ~= "develop" then
    LrApplicationView.switchToModule("develop")
  end
  local loaded = M.waitUntil(Timing.develop, function()
    if M.currentModule() ~= "develop" or not M.stillIsolated(catalog, photo) then
      return false
    end
    return HorizonMath.isFiniteNumber(M.readStraighten())
  end)
  if not loaded then
    return false
  end
  if not developOwned(catalog, photo) then
    return false
  end
  local toolSelected = readSelectedTool() ~= "crop"
  if toolSelected then
    LrDevelopController.selectTool("crop")
  end
  local sliderLagged = false
  local ready = M.waitUntil(Timing.develop, function()
    if not M.developCropOwned(catalog, photo) then return false end
    if sliderShowsPhoto(photo) then return true end
    sliderLagged = true
    return false
  end)
  return ready, sliderLagged, toolSelected
end

function M.snapshotDevelop(photo)
  return HorizonMath.normalizeDevelopSettings(photo:getDevelopSettings() or {})
end

local CROP_KEYS = {"CropAngle", "CropLeft", "CropTop", "CropRight", "CropBottom", "CropConstrainAspectRatio"}

-- retryWrite(inTime) repeats the write. It returns true once written, false
-- when the photo or its ownership changed, and "late" when inTime() fails
-- after its own checks. uiBefore is the slider value read just before the
-- first write.
function M.waitReadback(catalog, photo, target, eps, before, isCanceled, retryWrite, canRetry, uiBefore)
  if not HorizonMath.isFiniteNumber(eps) then
    eps = HorizonMath.READBACK_EPS
  end
  local deadline = LrDate.currentTime() + Timing.readback
  local observed = {}
  local stableSince, stableSamples, previous = nil, 0, nil
  before = before and HorizonMath.withCropDefaults(before)
  local baseline = before and HorizonMath.isFiniteNumber(before.CropAngle) and -before.CropAngle or nil
  -- Never let the unchanged baseline satisfy a requested correction, even
  -- when the correction is smaller than the usual SDK readback tolerance.
  if HorizonMath.isFiniteNumber(baseline) and math.abs(target-baseline)>1e-6 then
    eps=math.min(eps,math.abs(target-baseline)/2)
  end
  -- Retry only while the photo is still exactly as it was before the write.
  -- The slider of an ignored write can briefly show the value just sent and
  -- then the old value again. Any other slider value or crop change, even a
  -- brief one, ends retries; a retry is sent only once the old value is back.
  local untouched = retryWrite ~= nil and uiBefore ~= nil and before ~= nil
  local samples = 0
  observed.uiBefore, observed.baseline = uiBefore, baseline
  -- Recorded only: the first reason repeating the write stopped being allowed.
  local function endRetries(why, detail)
    if not untouched then return end
    untouched = false
    detail = detail or {}
    detail.why, detail.sample = why, samples
    observed.retryEnd = detail
  end
  local function changedCropKey(settings)
    settings = HorizonMath.withCropDefaults(settings)
    for _, key in ipairs(CROP_KEYS) do
      if settings[key] ~= before[key] then return key, settings[key] end
    end
  end
  local function leavesConfirmationTime()
    return LrDate.currentTime() + Timing.retryMargin <= deadline
  end
  observed.writeAttempts = 1
  local retryAfter = LrDate.currentTime() + Timing.retryDelay
  while LrDate.currentTime() < deadline do
    samples = samples + 1
    if isCanceled and isCanceled() then return false, "canceled", observed end
    if M.currentModule() ~= "develop" then
      return false, "module_changed", observed
    end
    if not M.stillIsolated(catalog, photo) then
      return false, "selection_changed", observed
    end
    if readSelectedTool() ~= "crop" then
      return false, "tool_changed", observed
    end
    local value = M.readStraighten()
    observed.ui = value
    if value == nil then
      -- The SDK can transiently return nil while the Crop control refreshes.
      -- Retry only inside the existing bounded verification window; a later
      -- success must still satisfy the stable UI and catalog checks below.
      stableSince, stableSamples, previous = nil, 0, nil
      while value == nil and LrDate.currentTime() < deadline do
        observed.readFailures = (observed.readFailures or 0) + 1
        LrTasks.sleep(0.05)
        if isCanceled and isCanceled() then return false, "canceled", observed end
        if M.currentModule() ~= "develop" then return false, "module_changed", observed end
        if not M.stillIsolated(catalog, photo) then return false, "selection_changed", observed end
        if readSelectedTool() ~= "crop" then return false, "tool_changed", observed end
        value = M.readStraighten()
        observed.ui = value
      end
      if value == nil then return false, "read_failed", observed end
    end
    -- UI values can update before the photo is committed. CropAngle is read-only
    -- here and has the opposite sign from the Develop straightenAngle control.
    observed.settings = M.snapshotDevelop(photo)
    local crop = observed.settings.CropAngle
    observed.saved = HorizonMath.isFiniteNumber(crop) and -crop or nil
    if before and not HorizonMath.nonCropSettingsEqual(before, observed.settings) then
      return false, "settings_changed_during_save", observed
    end
    local atStart = untouched and value == uiBefore
    if untouched and not atStart then
      if HorizonMath.isFiniteNumber(value) and math.abs(value - target) <= eps then
        observed.echo = observed.echo or {at=samples}
      else
        endRetries("ui", {ui=value})
      end
    elseif atStart and observed.echo and not observed.echo.back then
      observed.echo.back = samples
    end
    if untouched then
      local key, now = changedCropKey(observed.settings)
      if key then endRetries("crop", {key=key, before=before[key], now=now}) end
    end
    -- Lightroom can ignore Develop writes for a while after a photo opens,
    -- though the Crop tool already reads back a value. resetCrop and setValue
    -- are absolute, so repeating an untouched write cannot compound it.
    -- Attempts start about 0, 0.35, 1.05 and 2.45 s in; each later attempt
    -- leaves Timing.retryMargin to confirm it.
    local now = untouched and atStart and observed.writeAttempts < M.MAX_WRITE_ATTEMPTS
      and HorizonMath.isFiniteNumber(baseline) and math.abs(target - baseline) > eps
      and LrDate.currentTime()
    if now and now >= retryAfter and now + Timing.retryMargin <= deadline
      and (not canRetry or canRetry())
    then
      local retryOk, retryResult = LrTasks.pcall(function() return retryWrite(leavesConfirmationTime) end)
      if not retryOk or retryResult == false then
        observed.writeAttempts = observed.writeAttempts + 1
        return false, "write_retry_failed", observed
      end
      if retryResult == true then
        observed.writeAttempts = observed.writeAttempts + 1
        retryAfter = now + Timing.retryDelay * 2 ^ (observed.writeAttempts - 1)
        stableSince, stableSamples, previous = nil, 0, nil
      else
        -- The retry's own checks ran into the confirmation margin.
        endRetries("late")
      end
    end
    if HorizonMath.isFiniteNumber(value) and math.abs(value - target) <= eps
      and HorizonMath.isFiniteNumber(observed.saved) and math.abs(observed.saved - target) <= eps
    then
      -- CropAngle can precede Lightroom's crop-frame/aspect-lock save. Require
      -- a stable complete snapshot, not just the first matching angle, before
      -- declaring success or publishing this photo as a group reference.
      if previous and HorizonMath.tablesEqual(previous.settings, observed.settings)
        and HorizonMath.tablesEqual(previous.ui, value) then
        stableSamples = stableSamples + 1
      else
        stableSince, stableSamples = LrDate.currentTime(), 1
      end
      previous = {settings=observed.settings, ui=value}
      if stableSamples >= 3 and LrDate.currentTime() - stableSince >= Timing.stable
        and M.developCropOwned(catalog, photo) then
        return true, value, observed
      end
      if not M.stillIsolated(catalog, photo) then
        return false, "selection_changed", observed
      end
      if M.currentModule() ~= "develop" then return false, "module_changed", observed end
    else
      stableSince, stableSamples, previous = nil, 0, nil
    end
    LrTasks.sleep(0.05)
  end
  return false, "timeout", observed
end

return M
