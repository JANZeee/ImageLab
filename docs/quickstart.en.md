# ImageLab for Windows

Run the 0.18.1 portable build on Windows x64. First, export two labeled cars with no account or API key. Then try generating a scene and editing its dashboard with your own model account.

## 1. Open the workbench

1. Download `RAZERImageLab-0.18.1-windows-x64.zip` and the matching `.sha256` file from the release. GitHub's **Source code** archives are for developers.
2. In PowerShell in the download folder, run `Get-FileHash .\RAZERImageLab-0.18.1-windows-x64.zip -Algorithm SHA256`. Compare the entire hash to the first value in the checksum file. If they differ, stop and download both files again.
3. Choose **Extract All**. Keep `_internal` next to `RAZERImageLab.exe`. Open the extracted folder and double-click the EXE. You do not need Python or administrator privileges.
4. Keep the terminal open. If your browser does not open, copy the local address printed in the terminal. To stop the server, press `Ctrl+C` there.

Already using ImageLab? Back up your workspace before upgrading. Run `Try-ImageLab.cmd` to use separate settings and history for the 0.18 preview. Open `START-HERE.html` inside the extracted folder to read this guide offline.

![The home screen with new task options and the Asset library](images/quickstart/home-en.png)

## 2. Try an offline example

Open **Asset library**, select the base image pairs and choose **Sunset Valley · Two targets**. Turn on **Compare slider** and drag the green line to the left. Enable **Boxes**, then open **Labels → Annotations**. Two orange cars should have green reference boxes. These labels are included with the example, so the automatic annotation panel can still be empty.

![Two saved vehicle boxes in the Sunset Valley example](images/quickstart/compare-en.png)

Select **Export annotations → Current frame · Saved annotations → YOLO → Download ZIP**. Open `labels/game-apex-04.txt` in the archive. Its two lines should each begin with `2`, the vehicle class in this example's `classes.txt`. The matching image is `images/game-apex-04.png`. Class IDs may vary across datasets.

![The current frame export lists two vehicles in YOLO format](images/quickstart/export-en.png)

## 3. Connect a model for your own scenes

1. Open **API & model settings** at bottom left. Choose a provider such as Google Gemini or OpenAI, enter your own key and select **Test & connect**.
2. Select compatible models for generation, editing, removal, planning, review and recheck. Choose **Save model settings**.
3. The test checks vision and structured output. It does not check image quota. Cloud services receive the content needed for each request. Tests, generation, edits and reviews may incur charges. Only upload images you can share with the chosen provider.

![Empty connection form, provider picker and six agent roles](images/quickstart/settings-en.png)

## 4. Generate an image and choose what to label

Select **New task → Generate image**. Leave **Text only** selected. Paste this into **Scene prompt**.

> A 16:9 arcade racing screenshot at sunset. Chase camera behind a blue sports car. Two orange rivals ahead. The HUD reads LAP 2/3 and 143 km/h.

Choose **Custom prompt** under **Annotation mode** and enter this separate instruction.

> Box each visible car. Read the lap counter and speed.

Click **Generate scene**. The screenshot shows the form before connecting a provider. You can also start with **Upload image**. Auto-discover chooses labels from the image when you leave the default mode selected.

![Scene description and a separate annotation prompt](images/quickstart/generate-en.png)

## 5. Edit the speed and check the result

Read the actual dashboard first. If the original speed differs, substitute it in the edit instruction. Run the edit from the image preview.

> Change only the speed from 143 to 128 km/h. Keep the typeface, dashboard position, lap count, cars, camera and lighting unchanged.

1. Compare the two versions. Check that the new dashboard shows **128 km/h** and the lap counter still shows **2/3**.
2. Toggle **Boxes** and **OCR boxes** separately. Check each visible car and compare the new HUD reading to the displayed digits. The edit inherits your annotation rules and measures the new image again.
3. Inspect **Labels → Automatic annotations**. Dashed orange boxes need review. If some checks are missing, choose **Retry annotations**. Confirmed boxes stay visible during an incomplete text review. A retry may use paid quota.
4. Use **Download image and annotations** for the image and its available results. Check `discovery.json` for scene text and review records, and `targets.json` for boxes and cross-version IDs. To include candidates in the saved-label YOLO export, review and save their boxes first. A training export may withhold unverified results.

## Optional video analysis

You can play or download a generated video without analyzing every frame. Frame extraction and preview encoding in this portable build use [FFmpeg](https://ffmpeg.org/download.html) supplied separately. Put `ffmpeg.exe` on your PATH or set `IMAGEIO_FFMPEG_EXE` to its full path before starting ImageLab. Some local models may download weights on first use.
