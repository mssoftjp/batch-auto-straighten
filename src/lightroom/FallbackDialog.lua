local LOC = (_PLUGIN and dofile(_PLUGIN.path .. "/Localization.lua")) or LOC
local Dialogs = import "LrDialogs"
local Tasks = import "LrTasks"
local View = import "LrView"

-- Ask before image analysis replaces recorded camera-level data. Like review,
-- Return defaults to Skip and every other choice lives in the accessory view,
-- so a held key never sends a photo to image analysis.
return function(filename, photo, reason, options)
  local decision, diagnostic = "stop", nil
  local ok, err = Tasks.pcall(function()
    assert(options and options.isCanceled, "fallback context missing")
    if options.isCanceled() then return end

    local reasons = {
      camera_level_vertical = LOC("$$$/BatchAutoStraighten/CameraLevelVertical=Camera pointed up or down"),
      incompatible_edits = LOC("$$$/BatchAutoStraighten/CameraLevelEdits=Transform or lens distortion edits applied"),
    }
    local f = View.osFactory()

    local function choose(button, value)
      decision = value
      Dialogs.stopModalWithResult(button, "other")
    end

    local actions = f:row {
      fill_horizontal = 1,
      spacing = f:control_spacing(),
      f:push_button {
        title = LOC("$$$/BatchAutoStraighten/Text006=Stop Batch"),
        tooltip = LOC("$$$/BatchAutoStraighten/ReviewStopTip=Stop this batch and keep completed adjustments."),
        action = function(button) choose(button, "stop") end,
      },
      f:push_button {
        title = LOC("$$$/BatchAutoStraighten/FallbackAnalyzeRemaining=Analyze All Remaining"),
        tooltip = LOC("$$$/BatchAutoStraighten/FallbackAnalyzeRemainingTip=Use image analysis for this photo and for remaining photos in this batch whose recorded camera level cannot be used, without asking again."),
        action = function(button) choose(button, "analyze_all_remaining") end,
      },
      f:push_button {
        title = LOC("$$$/BatchAutoStraighten/FallbackSkipRemaining=Skip All Remaining"),
        tooltip = LOC("$$$/BatchAutoStraighten/FallbackSkipRemainingTip=Skip this photo and remaining photos in this batch whose recorded camera level cannot be used, without asking again."),
        action = function(button) choose(button, "skip_all_remaining") end,
      },
      f:spacer { fill_horizontal = 1 },
      f:push_button {
        title = LOC("$$$/BatchAutoStraighten/FallbackAnalyze=Use Image Analysis"),
        tooltip = LOC("$$$/BatchAutoStraighten/FallbackAnalyzeTip=Estimate this photo's tilt from the image. Your angle limits still apply, and matching photos in the same group can use this angle."),
        action = function(button) choose(button, "analyze") end,
      },
    }

    -- Lightroom builds a view from its table at once, so every row is added
    -- before f:column is called.
    local rows = {
      spacing = f:control_spacing(),
      f:static_text {
        title = filename,
        font = "<system/bold>",
      },
      f:catalog_photo {
        photo = photo,
        width = 640,
        height = 400,
        frame_width = 1,
      },
      f:static_text {
        width = 640,
        title = reasons[reason] or LOC("$$$/BatchAutoStraighten/CameraLevelUnreadable=No readable recorded camera level"),
      },
      f:static_text {
        width = 640,
        height_in_lines = 2,
        title = LOC("$$$/BatchAutoStraighten/FallbackNote=Use image analysis to estimate the tilt from the image, or skip this photo."),
      },
    }
    -- A skipped reference leaves its same-name photos unmatched, so say so
    -- only when this photo is one.
    if options.hasMatchingPhotos then
      rows[#rows + 1] = f:static_text {
        width = 640,
        height_in_lines = 2,
        title = LOC("$$$/BatchAutoStraighten/FallbackMatchingNote=Photos with the same name use this photo's angle. If you skip it, they are skipped too."),
      }
    end
    rows[#rows + 1] = f:static_text {
      width = 640,
      height_in_lines = 2,
      title = LOC("$$$/BatchAutoStraighten/FallbackRemainingNote=All Remaining includes this photo and later photos whose recorded camera level cannot be used. Photos with a usable recorded camera level continue normally."),
    }

    local result = Dialogs.presentModalDialog {
      title = LOC("$$$/BatchAutoStraighten/FallbackTitle=Recorded Camera Level Unavailable"),
      resizable = true,
      contents = f:column(rows),
      accessoryView = actions,
      actionVerb = LOC("$$$/BatchAutoStraighten/Text005=Skip"),
      cancelVerb = "< exclude >",
    }

    if result == "ok" then
      decision = "skip"
    elseif result ~= "other" and result ~= "cancel" and result ~= nil then
      error("unknown fallback dialog result: " .. tostring(result))
    end
  end)
  if not ok then diagnostic = tostring(err) end
  return decision, diagnostic
end
