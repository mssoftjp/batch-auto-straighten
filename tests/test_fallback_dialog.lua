-- Native Lightroom camera-data fallback dialog contract; no UI or real photo access.
local plugin = 'src/lightroom'

local reasons = {
  camera_data_unavailable = 'No readable recorded camera level',
  camera_level_vertical = 'Camera pointed up or down',
  incompatible_edits = 'Transform or lens distortion edits applied',
}

local function test(mode, reason, matching)
  local shown
  local f = {}
  for _, kind in ipairs({ 'catalog_photo', 'static_text', 'column', 'row', 'push_button', 'spacer' }) do
    local viewKind = kind
    -- Like Lightroom, a view is built from its table once; rows added to the
    -- view afterwards never appear, so the mock refuses them.
    f[kind] = function(_, args)
      local view = { kind = viewKind }
      for key, value in pairs(args) do view[key] = value end
      return setmetatable(view, { __newindex = function() error('a built view cannot be changed') end })
    end
  end
  f.control_spacing = function() return 8 end

  local dialogs = {}
  function dialogs.stopModalWithResult(_, result)
    dialogs.result = result
  end
  function dialogs.presentModalDialog(args)
    shown = args
    if mode == 'error' then error('dialog failed') end
    if mode == 'unknown' then return 'unexpected' end
    if mode == 'skip' then return 'ok' end
    if mode == 'cancel_result' then return 'cancel' end
    if mode == 'close' then return nil end
    local buttonIndex = ({
      stop = 1,
      analyze_all_remaining = 2,
      skip_all_remaining = 3,
      analyze = 5,
    })[mode]
    if buttonIndex then
      args.accessoryView[buttonIndex].action(args.accessoryView[buttonIndex])
      return dialogs.result
    end
    return nil
  end
  local imports = {
    LrDialogs = dialogs,
    LrTasks = { pcall = pcall },
    LrView = { osFactory = function() return f end },
  }
  local env = setmetatable({
    _PLUGIN = { path = plugin },
    import = function(name) return assert(imports[name]) end,
    LOC = function(value) return value:match('=(.*)$') end,
  }, { __index = _G })
  env.dofile = function(path)
    if path:match('Localization.lua$') then return env.LOC end
    return dofile(path)
  end

  local chunk = assert(loadfile(plugin .. '/FallbackDialog.lua'))
  setfenv(chunk, env)
  local ask = chunk()
  local photo = { id = 'photo' }
  local canceled = mode == 'early_cancel'
  local decision, err = ask('photo.NEF', photo, reason, { isCanceled = function() return canceled end, hasMatchingPhotos = matching })

  if mode == 'analyze' or mode == 'skip' or mode == 'analyze_all_remaining' or mode == 'skip_all_remaining' then
    assert(decision == mode and err == nil, mode)
  elseif mode == 'error' then
    assert(decision == 'stop' and err:find('dialog failed', 1, true))
  elseif mode == 'unknown' then
    assert(decision == 'stop' and err:find('unknown fallback dialog result: unexpected', 1, true))
  else
    assert(decision == 'stop' and err == nil, mode)
  end

  if mode == 'early_cancel' then
    assert(shown == nil)
    return
  end
  assert(shown.title == 'Recorded Camera Level Unavailable')
  assert(shown.actionVerb == 'Skip')
  assert(shown.cancelVerb == '< exclude >')
  assert(shown.otherVerb == nil)
  assert(shown.accessoryView.kind == 'row')
  assert(shown.accessoryView[1].title == 'Stop Batch')
  assert(shown.accessoryView[2].title == 'Analyze All Remaining')
  assert(shown.accessoryView[3].title == 'Skip All Remaining')
  assert(shown.accessoryView[4].kind == 'spacer' and shown.accessoryView[4].fill_horizontal == 1)
  assert(shown.accessoryView[5].title == 'Use Image Analysis')
  assert(shown.contents[1].title == 'photo.NEF')
  assert(shown.contents[2].kind == 'catalog_photo' and shown.contents[2].photo == photo)
  local text = {}
  for _, view in ipairs(shown.contents) do text[#text + 1] = view.title end
  text = table.concat(text, '\n')
  assert(text:find(reasons[reason] or reasons.camera_data_unavailable, 1, true), 'the reason is visible')
  assert(text:find('All Remaining', 1, true), 'the scope of All Remaining is visible')
  -- Skipping a reference also skips its same-name photos; say so only then.
  assert((text:find('If you skip it, they are skipped too.', 1, true) ~= nil) == (matching == true), 'matching note only for a reference')
end

local modes = { 'analyze', 'skip', 'stop', 'analyze_all_remaining', 'skip_all_remaining',
  'cancel_result', 'close', 'early_cancel', 'error', 'unknown' }
for _, mode in ipairs(modes) do
  test(mode, 'camera_data_unavailable')
end
test('analyze', 'camera_level_vertical')
test('analyze', 'incompatible_edits')
test('analyze', 'future_reason')
test('skip', 'camera_data_unavailable', true)
print('PASS: native camera-data fallback dialog (14 scenarios)')
