# Batch Auto Straighten

[日本語](#batch-auto-straighten-日本語)

**Straighten a whole batch of photos in Lightroom Classic in one step.**

Select photos, run the plug-in, and each photo gets its own straighten angle. RAW and JPEG versions of the same shot can be kept at the same angle. Everything runs on your Mac; your photos are never uploaded.

Until now, leveling many photos at once in Lightroom Classic meant using Transform (Upright). Batch Auto Straighten uses the familiar **Crop & Straighten** angle instead — the same angle you would set by hand — for every selected photo in one run.

![Batch Auto Straighten straightening 60 photos in one run](docs/media/batch-auto-straighten-demo.gif)

*60 photos straightened in one run. Processing is shown at 4× speed.*

## What It Does

Batch Auto Straighten estimates the tilt of each photo with its own analysis (not Lightroom's built-in Auto) and saves the result as the angle in **Crop & Straighten**. You can review and fine-tune any angle afterward, just as if you had set it yourself. Transform (Upright) settings are not changed.

In the Library Grid view, adjusted photos may show the **Photo has Develop adjustments** badge next to the crop badge. Lightroom marks changes made by a plug-in this way; only the crop and angle are changed.

Photos with no clear horizon or vertical lines may still need a manual touch-up.

## Requirements

- Adobe Lightroom Classic
- A Mac with Apple silicon (M series) running macOS 26 or later
- Access to the original photo files. Smart Previews alone are not enough; videos and photos with missing originals are skipped.

You do not need to install Python or Xcode. Windows and Intel Macs are not supported. The plug-in appears in English, or in Japanese when Lightroom Classic is set to Japanese.

## Install and Update

1. Download the latest `.dmg` or `.zip` from [GitHub Releases](https://github.com/mssoftjp/batch-auto-straighten/releases). Both contain the same plug-in.
2. Open the DMG or unzip the ZIP, then copy `BatchAutoStraighten.lrplugin` to a folder on your Mac where you plan to keep it, such as a **Lightroom Plug-ins** folder in your home folder. Do not add the copy inside the DMG.
3. In Lightroom Classic, choose **File → Plug-in Manager**, click **Add**, and select the copied plug-in.
4. Make sure it is enabled, then click **Done**.

If you move the plug-in folder later, add it again in Plug-in Manager.

**To update**, quit Lightroom Classic, replace the old copy with the new one, then reopen Lightroom Classic and check the version in Plug-in Manager.

## Straighten Your Photos

1. Select the photos in Lightroom Classic.
2. Choose **Library → Plug-in Extras → Batch Auto Straighten** (also available under **File → Plug-in Extras**).
3. Check the settings. Hover over any control for a short explanation.
4. Click **Straighten Photos**, then review the results.

For your first run, try a handful of photos to check the results. Your settings are saved when you click **Straighten Photos** and reused next time.

Below **Over the limit**, the dialog says whether your settings can bring up a prompt during processing, so you know whether to stay nearby.

## Choosing Settings

### Photos with the Same Name

If you shoot RAW + JPEG, the plug-in can give both files the same angle.

- **Match to RAW/DNG** (default) or **Match to JPEG/HEIF**: Straightens one photo as the reference and applies its angle to the others. If no photo in the chosen format is available, another eligible photo becomes the reference.
- **Straighten each photo**: Handles every photo on its own.

Photos are matched only when they are selected, in the same folder, and share the same filename apart from the extension (for example, `DSC0001.ARW` and `DSC0001.JPG`). Select every file you want to match.

### Tilt Estimation

- **Image analysis only** (default): Always estimates tilt from the image.
- **Prefer camera level (experimental)**: Uses the level the camera recorded when the plug-in can read it and it works with the photo's current edits. For other photos, asks before using image analysis.

When a photo's recorded level cannot be used, the batch asks what to do:

- **Use Image Analysis** or **Skip**: Estimates this photo's tilt from the image, or leaves the photo unchanged. Angles from image analysis still follow the angle limits. If this is the reference photo for a same-name group, skipping it prevents the other photos from being matched.
- **Analyze All Remaining** or **Skip All Remaining**: Applies to this photo and every later photo in this batch whose recorded level cannot be used.
- **Stop Batch**: Stops the batch and keeps completed adjustments.

The Details column in the results says why the recorded level was not used: none could be read, the camera was pointing up or down, or Transform or lens distortion edits prevent its use.

The plug-in reads the level wherever a camera records it in a known format, not from a list of camera models. Many Canon, Fujifilm, Leica, Nikon, OM System/Olympus, Panasonic, Pentax and Ricoh cameras record it, as do Apple devices such as iPhone. Sony photos have no readable level, so the batch asks about them.

### Angle Limits

A large correction may be a misreading, so you can limit how far the plug-in rotates a photo without asking. Limits range from 0° to 45° and default to 3° for both left and right. They are linked; click the chain button between the fields to set them separately.

The limit applies to the final angle, not to how much the angle changes.

When a correction exceeds the limit, choose **Review First** (default) to decide photo by photo, or **Skip** to leave those photos untouched. In the review dialog, the white frame shows the approximate crop after correction:

- **Apply Angle** or **Skip**: Applies or skips this correction. If this is the reference photo for a same-name group, applying it sets the angle for the other photos, while skipping it prevents them from being matched.
- **Apply All Remaining** or **Skip All Remaining**: Applies to this correction and every remaining over-limit correction in this batch.
- **Stop Batch**: Stops the batch and keeps completed adjustments.

"All Remaining" affects only over-limit photos in this batch and does not change your settings for next time.

### Adjusted Photos

This applies to photos that already have a straighten angle other than 0°. A photo that is only cropped, with a 0° angle, is not skipped by this setting.

- **Skip** (default): Leaves those photos as they are.
- **Straighten Again**: Straightens them again. **This also resets any crop you set by hand on those photos.** Running it again on photos that are already level may still change the angle slightly.

### Photo Display and Marks

**Minimize view changes** (default) keeps view switching to a minimum. **Show each photo** shows each processed photo in Develop. Skipped photos are not shown, except some photos that must be saved through Develop, such as mirrored photos: once a tilt is found, these are opened in Develop before their result is known, so they stay shown if they are then skipped.

To make photos easier to find afterward, you can set a flag, color label, or Quick Collection action separately for processed photos and skipped photos. Processed photos include those that needed no change. Videos and photos with missing originals appear as Skipped in the results but are not marked. All mark options default to **No Change**.

## Results, Stopping, and Recovery

When a batch finishes, a results dialog shows each photo's outcome. Photos to check come first: the photo the batch stopped at, then Needs review, Skipped and Unprocessed photos. The Details column explains any skips or problems, and why a photo's recorded camera level was not used. For a photo that needs review, hold the pointer over Details to see a diagnostic line, and include it if you report a problem.

| Result | Meaning |
|---|---|
| Applied | The new angle was saved. |
| Unchanged | No correction was needed, or the photo already matched its reference. |
| Skipped | Not corrected; see Details for the reason. |
| Needs review | Something went wrong or the save could not be confirmed. Check the photo and its History panel. |
| Unprocessed | The batch stopped before reaching this photo. |

Stopping a batch does not undo photos that are already done. If a batch stops, the results name the photo it stopped at and say how many photos were not processed. Processing may also stop if you change the selection, switch modules, or edit a photo while the batch is running. If a bundled tool cannot start on this Mac, the batch stops instead of trying the remaining photos, and the Details column shows the reason.

If a save could not be confirmed, the plug-in checks that photo again on the next run. It continues automatically when the result can be settled safely, and shows a recovery dialog only when it cannot. **Show Photo** opens the photo in Develop, **Keep Current Edits** keeps things as they are, and **Restore Crop and Angle** appears only when a restore is possible. If the photo is outside the current folder, collection or filter, Lightroom cannot select it; open **All Photographs** or turn off the filter, then run the plug-in again. After handling the notice, run the plug-in again to start a new batch.

## License

Original code and the bundled model are licensed under the [MIT License](LICENSE). See [NOTICE](NOTICE) for third-party licenses. Developers can find build instructions in the [development guide](https://github.com/mssoftjp/batch-auto-straighten/blob/main/docs/DEVELOPMENT.md).

---

# Batch Auto Straighten (日本語)

[English](#batch-auto-straighten)

**Lightroom Classicで、たくさんの写真の傾きをまとめて補正。**

写真を選んでプラグインを実行するだけで、1枚ずつに合った角度で補正します。同じカットのRAWとJPEGを同じ角度にそろえることもできます。処理はすべてMac上で行い、写真を外部へ送信することはありません。

これまでLightroom Classicで多くの写真の傾きをまとめて補正するには、「変形」（Upright）を使うしかありませんでした。Batch Auto Straightenは、手作業でもおなじみの **切り抜きと角度補正** の角度で、選択したすべての写真を一度に補正します。

![Batch Auto Straightenで60枚の写真を一度に補正する様子](docs/media/batch-auto-straighten-demo.gif)

*60枚の写真を一度に補正（処理中の部分は4倍速）。*

## できること

Lightroom標準の「自動」とは異なる独自の解析で写真ごとの傾きを推定し、**切り抜きと角度補正** の角度として保存します。自分で角度を設定したときと同じように、後から確認して微調整できます。「変形」（Upright）の設定は変更しません。

ライブラリのグリッド表示では、切り抜きバッジの横に「写真が現像調整されています」のバッジが表示されることがあります。プラグインによる調整をLightroomがこのように扱うためで、変更されるのは切り抜きと角度だけです。

水平線や垂直な線がはっきりしない写真では、手動での調整が必要になることがあります。

## 動作環境

- Adobe Lightroom Classic
- Appleシリコン（Mシリーズ）搭載Mac、macOS 26以降
- 写真の元ファイルにアクセスできること。スマートプレビューだけでは処理できず、動画と元ファイルが見つからない写真はスキップします。

PythonやXcodeのインストールは不要です。WindowsとIntel Macには対応していません。プラグインの画面は、Lightroom Classicの表示言語が日本語の場合は日本語、それ以外の場合は英語で表示されます。

## インストールと更新

1. [GitHub Releases](https://github.com/mssoftjp/batch-auto-straighten/releases) から最新の `.dmg` または `.zip` をダウンロードします。どちらにも同じプラグインが入っています。
2. DMGを開くかZIPを展開し、`BatchAutoStraighten.lrplugin` を今後移動しないMac上のフォルダ（例: ホームフォルダ内の **Lightroom Plug-ins** フォルダ）へコピーします。DMGの中にあるものをそのまま追加しないでください。
3. Lightroom Classicで **ファイル → プラグインマネージャー** を開き、**追加** をクリックしてコピーしたプラグインを選びます。
4. 有効になっていることを確認し、**完了** をクリックします。

後からプラグインのフォルダを移動した場合は、プラグインマネージャーで追加し直してください。

**更新するとき** は、Lightroom Classicを終了してから古いプラグインを新しいものに置き換えます。その後Lightroom Classicを起動し、プラグインマネージャーでバージョンを確認してください。

## 写真を補正する

1. Lightroom Classicで写真を選択します。
2. **ライブラリ → プラグインエクストラ → Batch Auto Straighten** を選びます（**ファイル → プラグインエクストラ** からも開けます）。
3. 設定を確認します。各項目にポインターを合わせると説明が表示されます。
4. **角度を補正** をクリックし、処理が終わったら結果を確認します。

初めてのときは、数枚で試して仕上がりを確かめるのがおすすめです。設定は **角度を補正** をクリックしたときに保存され、次回も使われます。

**上限を超えた場合** の下に、今の設定で処理の途中に確認画面が表示されることがあるかどうかが表示されます。その場を離れてよいかの目安にしてください。

## 設定を選ぶ

### 同名写真の処理

RAW + JPEGで撮影している場合、両方を同じ角度にそろえられます。

- **RAW/DNGに合わせる**（初期値）/ **JPEG/HEIFに合わせる**: 1枚を基準に補正し、その角度をほかの写真にも適用します。指定した形式の写真がない場合は、ほかの対象写真が基準になります。
- **写真ごとに角度補正**: すべての写真を個別に補正します。

同じフォルダにあり、拡張子を除いたファイル名が一致する選択中の写真が対象です（例: `DSC0001.ARW` と `DSC0001.JPG`）。角度をそろえたい写真はすべて選択してください。

### 傾きの推定

- **画像解析のみ**（初期値）: 常に画像から傾きを推定します。
- **撮影時の水準器情報を優先（試験的）**: 撮影時の水準器情報を読み取れて、現在の編集内容と併用できる場合はそれを使います。それ以外の写真は、画像解析を使う前に確認します。

撮影時の水準器情報を使えない写真があると、どう処理するかを確認する画面が表示されます。

- **画像解析を使う** / **スキップ**: この写真の傾きを画像から推定するか、変更せずに残します。画像解析で求めた角度にも上限が適用されます。同名写真の基準写真である場合、スキップするとほかの写真も角度を合わせられなくなります。
- **以降すべて画像解析** / **以降すべてスキップ**: この写真と、今回の処理で以降に水準器情報を使えない写真すべてに適用します。
- **処理を中止**: 処理を中止します。完了した補正は残ります。

水準器情報を使わなかった理由は、結果の「詳細」欄に表示されます（読み取れる情報がない、カメラが上か下を向いていた、変形またはレンズのゆがみ補正があるため使えない、のいずれか）。

水準器情報は、対象機種の一覧ではなく、カメラが既知の形式で記録しているかどうかで読み取ります。Canon、Fujifilm、Leica、Nikon、OM System/Olympus、Panasonic、Pentax、Ricohの多くのカメラと、iPhoneなどのAppleデバイスが記録しています。Sony機の写真には読み取れる水準器情報がないため、確認画面が表示されます。

### 角度の上限

大きな補正は誤判定の可能性もあるため、確認なしで回転を許可する角度の上限を設定できます。0〜45°の範囲で指定でき、初期値は左右とも3°です。左右の上限は連動しており、入力欄の間にある鎖ボタンをクリックすると別々に設定できます。

上限は補正後の角度に対するもので、角度の変化量ではありません。

上限を超えたときの動作は、1枚ずつ判断する **適用前に確認**（初期値）、または補正せずにそのまま残す **スキップ** から選びます。確認画面の白い枠は、補正後の切り抜き範囲の目安です。

- **角度を適用** / **スキップ**: この補正を適用するかどうかを選びます。同名写真の基準写真である場合、適用した角度は同じグループのほかの写真にも使われ、スキップするとほかの写真も角度を合わせられなくなります。
- **以降すべて適用** / **以降すべてスキップ**: この補正と、今回の処理で上限を超える残りの補正すべてに適用します。
- **処理を中止**: 処理を中止します。完了した補正は残ります。

「以降すべて」は今回の処理で上限を超えた写真だけが対象で、次回の設定は変わりません。

### 角度補正済みの写真

すでに0°以外の補正角度が設定されている写真の扱いです。角度が0°のまま切り抜きだけを行った写真は、この設定ではスキップされません。

- **スキップ**（初期値）: そのまま残します。
- **もう一度補正**: 改めて角度を補正します。**その写真で手動で設定した切り抜き範囲もリセットされます。** すでに水平な写真に再度実行した場合でも、角度がわずかに変わることがあります。

### 処理中の表示と目印

**画面切り替えを抑える**（初期値）は、画面の切り替えを最小限に抑えます。**1枚ずつ表示** は、処理した写真を1枚ずつ現像モジュールで表示します。スキップした写真は表示しません。ただし、左右反転した写真など現像モジュールで保存する写真は、傾きを推定できた時点で、結果が決まる前に現像モジュールで開くため、その後スキップになっても表示されます。

後から写真を探しやすくするため、処理した写真とスキップした写真のそれぞれに対して、フラグ、カラーラベル、クイックコレクションの操作を設定できます。処理した写真には「変更不要」だった写真も含まれます。動画と元ファイルが見つからない写真は、結果では「スキップ」と表示されますが、目印は付きません。初期値はすべて **変更しない** です。

## 結果の確認・中止・復旧

処理が終わると結果ダイアログが開き、写真ごとの結果が表示されます。確認が必要な写真ほど上に並びます（処理が止まった写真、「要確認」「スキップ」「未処理」の順）。スキップや問題の理由と、撮影時の水準器情報を使わなかった理由は「詳細」欄に表示されます。「要確認」の写真は「詳細」欄にポインターを合わせると診断情報が表示されます。問題を報告するときは、この診断情報も添えてください。

| 結果 | 意味 |
|---|---|
| 角度補正済み | 新しい角度を保存しました。 |
| 変更不要 | 補正の必要がなかったか、すでに基準写真と同じ角度でした。 |
| スキップ | 補正していません。理由は「詳細」を確認してください。 |
| 要確認 | 処理に失敗したか、保存を確認できませんでした。写真とヒストリーパネルを確認してください。 |
| 未処理 | この写真の前で処理が止まりました。 |

処理を中止しても、すでに補正が完了した写真は元に戻りません。処理が止まった場合は、どの写真で止まったかと、処理されなかった枚数が結果に表示されます。処理中に写真の選択やモジュールを切り替えたり、写真を編集したりすると、処理が中止されることがあります。付属のツールがこのMacで起動できない場合は、残りの写真を処理せずに止まり、「詳細」欄に理由が表示されます。

保存を確認できなかった写真がある場合、次回の実行時にもう一度状態を確認します。問題なく解決できればそのまま処理を続け、解決できない場合にだけ復旧用の画面が表示されます。**写真を表示** は現像モジュールで写真を開き、**現在の編集を保持** は今の状態のまま残します。**切り抜きと角度を復元** は、復元できる場合にのみ表示されます。写真が今表示しているフォルダーやコレクションの外にあるか、フィルターで隠れている場合は選択できません。**すべての写真** を開くかフィルターをオフにしてから、もう一度プラグインを実行してください。確認が済んだら、もう一度プラグインを実行して新しい処理を始めてください。

## ライセンス

独自のコードと同梱モデルには [MIT License](LICENSE) が適用されます。第三者のライセンスは [NOTICE](NOTICE) を参照してください。開発者向けのビルド方法は [開発ガイド](https://github.com/mssoftjp/batch-auto-straighten/blob/main/docs/DEVELOPMENT.md) にあります。
