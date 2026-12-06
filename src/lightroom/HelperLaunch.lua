local LOC = (_PLUGIN and dofile(_PLUGIN.path .. "/Localization.lua")) or LOC
--[[
  Launch the selected helper once per photo. JSON files are the API, not stdout.
  LrTasks.execute is yield-safe. Both helpers enforce their own process bound.
  Failures return a kind: "blocked", "timeout", "startup" (non-zero exit with no
  output, so the helper never produced a result) or "failed".
]]

local LrFileUtils = import "LrFileUtils"
local LrPathUtils = import "LrPathUtils"
local LrTasks = import "LrTasks"

local HelperLaunch = {}

-- SIGALRM: the helpers' own process deadline.
local TIMEOUT_SIGNAL = 14
local STDERR_TAIL_BYTES = 1000

local function shellQuote(path)
  return "'" .. string.gsub(tostring(path), "'", "'\\''") .. "'"
end

function HelperLaunch.blockedMessage()
  return LOC("$$$/BatchAutoStraighten/HelperBlocked=A bundled tool could not run. macOS may have blocked it. Connect to the internet and retry with the latest signed, notarized release. If it still fails, check System Settings → Privacy & Security.")
end

function HelperLaunch.unavailableMessage()
  return LOC("$$$/BatchAutoStraighten/HelperUnavailable=A bundled analysis tool could not start on this Mac. Make sure the Mac has Apple silicon and macOS 26 or later, then reinstall the latest release from the official GitHub Releases page.")
end

-- On macOS, LrTasks.execute returns the raw wait status: the exit code times
-- 256, or the number of the signal that ended the process. When the shell runs
-- the helper as a child, as with the stderr redirect, it reports a signal as
-- exit 128 + n. Returns the exit code, or nil and the signal number.
function HelperLaunch.decodeStatus(status)
  if type(status) ~= "number" or status == 0 then
    return 0, nil
  end
  if status >= 256 then
    local code = math.floor(status / 256)
    if code > 128 and code < 160 then
      return nil, code - 128
    end
    return code, nil
  end
  return nil, status % 128
end

function HelperLaunch.isBlockedStatus(status)
  -- Raw 9, 126 and 137 are kept from earlier observations.
  if status == 9 or status == 126 or status == 137 then
    return true
  end
  local code, signal = HelperLaunch.decodeStatus(status)
  return signal == 9 or code == 126 or code == 137
end

function HelperLaunch.isBlockedError(err)
  return err == HelperLaunch.blockedMessage()
end

local function binaryPath()
  return LrPathUtils.child(LrPathUtils.child(_PLUGIN.path, "bin"), "horizon-helper")
end

local function replacePlain(text, old, new)
  if old == "" then return text end
  local out, start = {}, 1
  while true do
    local i, j = string.find(text, old, start, true)
    if not i then break end
    out[#out + 1] = string.sub(text, start, i - 1) .. new
    start = j + 1
  end
  out[#out + 1] = string.sub(text, start)
  return table.concat(out)
end

-- The end of the helper's stderr on one line, e.g. a dyld "Symbol not found".
local function stderrTail(path)
  local handle = io.open(path, "rb")
  if not handle then return nil end
  local size = handle:seek("end") or 0
  handle:seek("set", math.max(0, size - STDERR_TAIL_BYTES))
  local text = handle:read("*a") or ""
  handle:close()
  text = replacePlain(text, tostring(_PLUGIN.path), "<plug-in>")
  text = string.gsub(string.gsub(text, "%s+", " "), "^ ", "")
  text = string.gsub(text, " $", "")
  return text ~= "" and text or nil
end

local function failureText(status, errPath)
  local code, signal = HelperLaunch.decodeStatus(status)
  local text = signal and ("helper signal " .. signal) or ("helper exit " .. tostring(code))
  local tail = stderrTail(errPath)
  return tail and (text .. ": " .. tail) or text
end

function HelperLaunch.run(photoId, imagePath, outputPath, originalPath, tiltSource)
  local usesImageAnalysis = tiltSource == "imageAnalysis"
  local bin = usesImageAnalysis and LrPathUtils.child(_PLUGIN.path, "bin/image-analysis-helper") or binaryPath()
  if not LrFileUtils.exists(bin) then
    if usesImageAnalysis then return false, LOC("$$$/BatchAutoStraighten/ImageAnalysisMissing=The bundled image-analysis tool is missing. Reinstall the plug-in from the official GitHub Releases page."), "startup" end
    return false, LOC("$$$/BatchAutoStraighten/Text096=The bundled camera-level tool is missing. Reinstall the plug-in from the official GitHub Releases page."), "startup"
  end
  if LrFileUtils.exists(outputPath) then
    LrFileUtils.delete(outputPath)
  end
  local extra = ""
  if not usesImageAnalysis and type(originalPath) == "string" and originalPath ~= "" then
    extra = " --original " .. shellQuote(originalPath)
  end
  local errPath = outputPath .. ".stderr"
  local cmd = string.format(
    "%s --id %s --image %s --output %s%s 2> %s",
    shellQuote(bin),
    shellQuote(photoId),
    shellQuote(imagePath),
    shellQuote(outputPath),
    extra,
    shellQuote(errPath)
  )
  local status = LrTasks.execute(cmd)
  if HelperLaunch.isBlockedStatus(status) then
    return false, HelperLaunch.blockedMessage(), "blocked"
  end
  if status ~= 0 then
    local _, signal = HelperLaunch.decodeStatus(status)
    if signal == TIMEOUT_SIGNAL then
      return false, "helper timed out", "timeout"
    end
    return false, failureText(status, errPath), LrFileUtils.exists(outputPath) and "failed" or "startup"
  end
  if not LrFileUtils.exists(outputPath) then
    return false, "helper produced no output", "failed"
  end
  return true
end

function HelperLaunch.preview(imagePath, outputPath, degrees)
  if not LrFileUtils.exists(binaryPath()) then return false end
  if LrFileUtils.exists(outputPath) then LrFileUtils.delete(outputPath) end
  local cmd = string.format("%s --id preview --image %s --output %s --preview-degrees %s",
    shellQuote(binaryPath()),shellQuote(imagePath),shellQuote(outputPath),shellQuote(string.format("%.10f",degrees)))
  return LrTasks.execute(cmd) == 0 and LrFileUtils.exists(outputPath) ~= false and LrFileUtils.exists(outputPath) ~= nil
end

return HelperLaunch
