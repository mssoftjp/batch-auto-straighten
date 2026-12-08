-- Results retain five aligned columns for every photo in one scroll area.
-- No selected-photo panel may leave a different photo below the visible rows.
local plugin='src/lightroom'
local function test(count)
  local factory=setmetatable({},{__index=function(_,kind)
    return function(_,spec)spec.kind=kind;return spec end
  end})
  local rows={}
  for i=1,count do
    rows[i]={filename=string.format('photo-%04d.ARW',i),status=i<=2 and 'applied' or 'unprocessed',
      reason=i<=2 and 'applied' or 'settings_changed',before=0,after=.37,source='image_analysis'}
  end
  if count>2 then rows[count].referenceFilename='reference.ARW';rows[count].mark='Saved label' end
  local report,shown
  local imports={
    LrView={osFactory=function()return factory end},
    LrPathUtils={getStandardFilePath=function()return '/Accounts/some-one' end},
    LrDialogs={presentModalDialog=function(info)
      shown=(shown or 0)+1
      assert(info.actionVerb=='Done')
      local main=info.contents
      local scroll,header
      for _,view in ipairs(main)do
        if view.kind=='scrolled_view' then assert(not scroll);scroll=view end
        if view.kind=='row' then assert(not header,'only column header is outside the table');header=view end
        assert(view.kind~='simple_list','do not flatten table columns into one list title')
        assert(view.kind~='push_button','no paging buttons')
      end
      assert(scroll and main[#main]==scroll,'no detached photo details below the table')
      assert(scroll.vertical_scroller and not scroll.horizontal_scroller)
      assert(header and #header==5,'fixed five-column header')
      for i,label in ipairs({'Photo','Result','Angle','Method','Details'})do
        assert(header[i].title==label,'column labels stay above the corresponding data')
      end
      assert(main[2].title:find('Applied: '..math.min(count,2),1,true))
      if count>2 then assert(main[2].title:find('Unprocessed: '..count-2,1,true))end
      local index=0
      local shownRows=report.displayOrder(rows)
      for _,view in ipairs(scroll[1])do
        if view.kind=='row' then
          index=index+1
          assert(#view==5,'every photo has all five columns')
          local expected=report.rowValues(shownRows[index])
          for col,cell in ipairs(view)do
            assert(cell.title==expected[col],'all values remain on the correct photo row')
            assert(cell.width==header[col].width,'data cells align with the fixed header')
            assert(cell.tooltip==expected[col],'full text stays available when a cell wraps or truncates')
            assert(cell.height_in_lines==view[1].height_in_lines,'cells within each row share a height')
          end
          assert(view[1].title==shownRows[index].filename,'every photo appears once in order')
        end
      end
      assert(index==count,'all photos remain in the same scroll area')
      return 'ok'
    end},
  }
  local env=setmetatable({_PLUGIN={path=plugin},LOC=function(s)return (s:match('=(.*)$'):gsub('%^n','\n'))end,
    import=function(name)return assert(imports[name],name)end},{__index=_G})
  env.dofile=function(path)
    if path:match('Localization.lua$')then return env.LOC end
    local f=assert(loadfile(path));setfenv(f,env);return f()
  end
  report=env.dofile(plugin..'/ResultDialog.lua')
  assert(report.show(rows,'Stopped',false)=='ok')
  assert(shown==1,'one result modal')
end
for _,count in ipairs({0,1,50,51,120,3180})do test(count)end
-- A helper that cannot start names the problem and keeps its stderr in Details.
do
  local env=setmetatable({_PLUGIN={path=plugin},LOC=function(s)return (s:match('=(.*)$'):gsub('%^n','\n'))end,
    import=function()return {osFactory=function()return {} end,getStandardFilePath=function()return '/Accounts/some-one' end}end},{__index=_G})
  env.dofile=function(path)
    if path:match('Localization.lua$')then return env.LOC end
    local f=assert(loadfile(path));setfenv(f,env);return f()
  end
  local report=env.dofile(plugin..'/ResultDialog.lua')
  local values=report.rowValues({filename='DSC_0001.NEF',status='fail',reason='helper_unavailable',source='image_analysis',
    detail='helper exit 255: Symbol not found: _dup3'})
  assert(values[5]:find('Could not start the analysis tool',1,true),'startup failure has a readable reason')
  assert(not values[5]:find('_dup3',1,true),'the visible cell shows only the readable reason')
  local diagnostic=report.diagnostic({filename='DSC_0001.NEF',status='fail',reason='helper_unavailable',source='image_analysis',
    detail='helper exit 255: Symbol not found: _dup3'})
  assert(diagnostic:find('helper_unavailable: helper exit 255: Symbol not found: _dup3',1,true),'the diagnostic keeps the helper stderr')
end
-- Details say why recorded camera data was not used, whatever the result.
do
  local env=setmetatable({_PLUGIN={path=plugin},LOC=function(s)return (s:match('=(.*)$'):gsub('%^n','\n'))end,
    import=function()return {osFactory=function()return {} end,getStandardFilePath=function()return '/Accounts/some-one' end}end},{__index=_G})
  env.dofile=function(path)
    if path:match('Localization.lua$')then return env.LOC end
    local f=assert(loadfile(path));setfenv(f,env);return f()
  end
  local report=env.dofile(plugin..'/ResultDialog.lua')
  local applied=report.rowValues({filename='DSC_0001.ARW',status='applied',reason='applied',source='image_analysis',
    before=0,after=1.2,cameraFallback='camera_data_unavailable'})
  assert(applied[4]=='Image analysis','applied row names image analysis')
  assert(applied[5]=='No readable recorded camera level','applied row explains the fallback')
  local skipped=report.rowValues({filename='DSC_0002.NEF',status='skip',reason='camera_data_skipped',
    cameraFallback='camera_level_vertical'})
  assert(skipped[5]:find('Skipped without image analysis',1,true),'skipped row names the choice')
  assert(skipped[5]:find('Camera pointed up or down',1,true),'skipped row explains why')
  local marked=report.rowValues({filename='DSC_0004.ARW',status='applied',reason='applied',source='image_analysis',
    before=0,after=1,cameraFallback='camera_data_unavailable',mark='Flag: Pick'})
  assert(marked[5]=='Flag: Pick\nNo readable recorded camera level','the reason keeps its own line after a mark')
  local unchanged=report.rowValues({filename='DSC_0005.ARW',status='noop',reason='below_deadband',source='image_analysis',
    before=0,after=0,cameraFallback='camera_level_vertical'})
  assert(unchanged[5]=='No correction needed\nCamera pointed up or down','unchanged row explains the fallback')
  local failed=report.rowValues({filename='DSC_0006.ARW',status='fail',reason='helper_failed',source='image_analysis',
    detail='exit 1',cameraFallback='incompatible_edits'})
  assert(failed[5]:find('Transform or lens distortion edits applied',1,true),'failed row explains the fallback')
  assert(not failed[5]:find('helper_failed',1,true),'failed row shows no internal reason')
  assert(report.diagnostic({status='fail',reason='helper_failed',detail='exit 1'}):find('helper_failed: exit 1',1,true),
    'failed row keeps its diagnostic detail')
  local plain=report.rowValues({filename='DSC_0003.ARW',status='applied',reason='applied',source='camera_roll',before=0,after=1})
  assert(plain[5]=='','camera-level rows keep empty Details')
end
-- The 0.20.0 field stop: the visible cell says what happened in plain words,
-- the tooltip keeps a short diagnostic line, and the photo the batch stopped
-- at is named and listed first with the count of photos left unprocessed.
do
  local shown
  local factory=setmetatable({},{__index=function(_,kind)
    return function(_,spec)spec.kind=kind;return spec end
  end})
  local imports={LrView={osFactory=function()return factory end},
    LrPathUtils={getStandardFilePath=function(name)assert(name=='home');return '/Accounts/some-one' end},
    LrDialogs={presentModalDialog=function(info)shown=info.contents;return 'ok' end}}
  local env=setmetatable({_PLUGIN={path=plugin},LOC=function(s)return (s:match('=(.*)$'):gsub('%^n','\n'))end,
    import=function(name)return assert(imports[name],name)end},{__index=_G})
  env.dofile=function(path)
    if path:match('Localization.lua$')then return env.LOC end
    local f=assert(loadfile(path));setfenv(f,env);return f()
  end
  local report=env.dofile(plugin..'/ResultDialog.lua')
  local stopped={filename='IMG_0151.NEF',status='fail',reason='apply_failed',source='image_analysis',stoppedBatch=true,
    applyErr='[string "BatchAutoStraighten.lua"]:1114: reset_crop_unconfirmed: timeout ui=2.40 saved=2.40'}
  local rows={
    {filename='IMG_0147.NEF',status='skip',reason='no_horizon',source='image_analysis'},
    {filename='IMG_0148.NEF',status='applied',reason='applied',source='image_analysis',before=2.40,after=2.85},
    {filename='IMG_0149.NEF',status='fail',reason='helper_failed',detail='exit 1\n/Accounts/some-one/Library/x: denied'},
    stopped,
  }
  for i=1,3 do rows[#rows+1]={filename=string.format('IMG_%04d.NEF',151+i),status='unprocessed',reason='unprocessed'} end
  local visible=report.rowValues(stopped)[5]
  assert(visible=='Could not complete the adjustment','the cell shows only the plain cause')
  local diagnostic=report.diagnostic(stopped)
  assert(diagnostic=='Diagnostic information: apply_failed: BatchAutoStraighten.lua:1114: reset_crop_unconfirmed: timeout ui=2.40 saved=2.40',
    'the diagnostic keeps the reason, file, line and values: '..diagnostic)
  local other=report.diagnostic(rows[3])
  assert(not other:find('\n',1,true) and not other:find('some-one',1,true) and other:find('~/Library/x',1,true),
    'one line without the home folder: '..other)
  assert(#report.diagnostic({status='fail',reason='exception',detail=string.rep('x',2000)})<=330,'the line stays short')
  assert(report.diagnostic(rows[2])==nil,'only photos that need review carry a diagnostic')
  local order={}
  for i,r in ipairs(report.displayOrder(rows))do order[i]=r.filename end
  assert(table.concat(order,' ')=='IMG_0151.NEF IMG_0149.NEF IMG_0147.NEF IMG_0152.NEF IMG_0153.NEF IMG_0154.NEF IMG_0148.NEF',
    'stopped photo, Needs review, Skipped, Unprocessed, Applied: '..table.concat(order,' '))
  assert(report.show(rows,'Stopped due to an error.',true)=='ok')
  local texts={}
  for _,view in ipairs(shown)do if view.kind=='static_text' then texts[#texts+1]=view.title end end
  local joined=table.concat(texts,'\n')
  assert(joined:find('The batch stopped at IMG_0151.NEF, which is listed first.',1,true),joined)
  assert(joined:find('3 photos were not processed. Completed adjustments were kept.',1,true),joined)
  local firstRow
  for _,view in ipairs(shown[#shown][1])do if view.kind=='row' then firstRow=view;break end end
  assert(firstRow[1].title=='IMG_0151.NEF')
  assert(firstRow[5].title==visible and firstRow[5].tooltip==visible..'\n'..diagnostic,'the tooltip adds the diagnostic line')
  assert(firstRow[1].tooltip=='IMG_0151.NEF','other cells keep their own text as the tooltip')
  rows={{filename='a.ARW',status='applied',reason='applied',before=0,after=1},{filename='b.ARW',status='unprocessed',reason='canceled'}}
  assert(report.show(rows,'Processing stopped.',false)=='ok')
  texts={}
  for _,view in ipairs(shown)do if view.kind=='static_text' then texts[#texts+1]=view.title end end
  joined=table.concat(texts,'\n')
  assert(not joined:find('stopped at',1,true),'a stop no photo caused names no photo')
  assert(joined:find('1 photo was not processed. Completed adjustments were kept.',1,true),joined)
end
print('PASS: 0, 1, 50, 51, 120 and 3180 results retain five aligned columns; no detached details or paging')
