# ImageLab for Windows

[简体中文](quickstart.zh-CN.md) · Windows x64 · 0.18.6 · [Mac guide](macOS.md)

Start with two labeled cars and export a YOLO dataset without an API key. With a connected model, you can then generate a rally scene, edit the speed and check the new reading.

![Isobrake Drift after the edit, with two car boxes, OCR, relative depth and segmentation](images/quickstart/rally-en.png)

**What to look for** — In this saved Isobrake Drift run, the dashboard now reads **128 KM/H**. The green reference boxes come from two reviewed car masks. The cyan boxes mark text. The **Labels** tab shows depth and segmentation for the same image.

## 1. Open the workbench

Back up your workspace before upgrading. To try ImageLab with separate settings and history, run `Try-ImageLab.cmd` instead of the EXE in step 3.

1. Download the [portable ZIP](https://github.com/JANZeee/ImageLab/releases/download/v0.18.6/RAZERImageLab-0.18.6-windows-x64.zip) and its [SHA-256 checksum](https://github.com/JANZeee/ImageLab/releases/download/v0.18.6/RAZERImageLab-0.18.6-windows-x64.sha256) from GitHub Releases.
2. In PowerShell in the download folder, run `Get-FileHash .\RAZERImageLab-0.18.6-windows-x64.zip -Algorithm SHA256`. Compare the entire hash to the first value in the checksum file. If they differ, stop and download both files again.
3. Choose **Extract All**. Keep `_internal` next to `RAZERImageLab.exe`. Open the extracted folder and double-click the EXE. You do not need Python or administrator privileges.
4. Keep the terminal open. If your browser does not open, copy the local address printed in the terminal. To stop the server, press `Ctrl+C` there.

Open `START-HERE.html` for the offline guide. If ImageLab finds existing settings, models or tasks, it may open the workbench directly. Start the wizard anytime from **API & Model Settings**.

**First launch**

1. **Environment** — Check workspace access, disk space, local inference and the bundled FFmpeg. For local analysis, ImageLab tries DirectML and can use the CPU if a GPU is unavailable. To force CPU mode, set `IMAGELAB_DEVICE=cpu` before launch.
2. **Local models** — Download the models you need or import an offline model ZIP. You can verify weights later in **API & Model Settings → Local models**. For local English text recognition, choose PP-OCR under **Automatic annotations**.
3. **API** — Skip this step for the offline example below. For cloud features, select a provider, enter your key, test the connection and save the settings. The test may use paid quota.
4. **Finish** — Enter the workbench. The example below uses saved labels and works without a model download.

![The first launch guide shows all four local models ready after download](images/quickstart/setup-en.png)

![The home screen with new task options and the Asset library](images/quickstart/home-en.png)

## 2. Try an offline example

Open **Asset library**, select the base image pairs and choose **Sunset Valley · Two targets**. Turn on **Compare slider** and drag the green line to the left. Enable **Boxes**, then open **Labels → Annotations**. Two orange cars should have green reference boxes. These labels are included with the example, so the automatic annotation panel can still be empty.

![Two saved vehicle boxes in the Sunset Valley example](images/quickstart/compare-en.png)

Select **Export annotations → Current frame · Saved annotations → YOLO → Download ZIP**. Open `labels/game-apex-04.txt` in the archive. Its two lines should each begin with `2`, the vehicle class in this example's `classes.txt`. The matching image is `images/game-apex-04.png`. Class IDs may vary across datasets.

![The current frame export lists two vehicles in YOLO format](images/quickstart/export-en.png)

## 3. Connect a model for your own scenes

If you already saved a working connection and model choices in the wizard, continue to step 4.

1. Open **API & model settings** at bottom left. Choose a provider such as Google Gemini or OpenAI, enter your own key and select **Test & connect**.
2. Select compatible models for generation, editing, removal, planning, review and recheck. Choose **Save model settings**.
3. The test checks vision and structured output. It does not check image quota. Cloud services receive the content needed for each request. Tests, generation, edits and reviews may incur charges. Only upload images you can share with the chosen provider.

![Empty connection form, provider picker and six agent roles](images/quickstart/settings-en.png)

## 4. Generate a rally scene and choose what to label

Choose **New task → Generate image**. Name the project **Isobrake Drift**, keep **Text only** and set **Aspect ratio** to **16:9**. These short practice prompts recreate the task shown above. Your image may differ.

In **Scene prompt**, describe what should appear in the image.

> A 16:9 gameplay screenshot from Isobrake Drift, an original rally game. Follow a blue car chasing a red and white rival into a wet quarry bend. Show STAGE 2/3 at top left, GEAR 4 and 146 KM/H at bottom right.

For **Annotation mode**, select **Custom prompt**. In **Annotation Prompt**, describe what to find in the finished image.

> Box both rally cars. Read the stage, gear and speed. Exclude reflections and roadside signs.

![Isobrake Drift with separate scene and annotation instructions and a 16:9 aspect ratio](images/quickstart/generate-en.png)

Click **Generate scene**. The screenshot shows a disconnected workspace. If the button is disabled, connect a model in step 3. You can also start with **Upload image**. Leave **Auto-discover** selected to let the model choose targets and text.

## 5. Change the speed and check the new labels

Open **Labels → HUD labels**. Compare the speed with the dashboard. In this run both read **146**. If yours differs, use the number on your image in the edit instruction.

> Change only the speed from 146 to 128 KM/H. Keep GEAR 4, STAGE 2/3, both cars and the camera unchanged.

![Before the edit, the dashboard and HUD labels both read 146 and the instruction requests 128](images/quickstart/edit-en.png)

Select **Run edit**. The new version inherits your annotation rules and runs detection again. In **Version history**, switch between the two images and check the result.

![After the edit, the dashboard and HUD label agree on 128, with gear 4 and stage 2/3 unchanged](images/quickstart/detail-en.png)

1. Check that the dashboard and speed label both read **128**, while **GEAR 4** and **STAGE 2/3** stay unchanged. Expand **View pixels** to inspect the region used for the reading.
2. Toggle **Boxes** and **OCR boxes** separately. Check that the car boxes follow the vehicles and the text boxes fit the digits. In **Labels → Automatic annotations**, review dashed orange boxes. If checks are missing, **Retry annotations** may use paid quota.
3. In a new task, choose **Download image and annotations**. Check `discovery.json` for scene text and reviews and `targets.json` for boxes and cross-version IDs when available. For the YOLO export in step 2, review and save candidate boxes first. Training exports can exclude unverified labels.

## Optional video analysis

You can play or download a generated video immediately. To analyze it, open **Frame analysis (optional)**, select only the layers you need and click **Start analysis**. Choose **Four panels** to compare the same frame across views.

![Summit Loop with the original frame, moving labels, relative depth and segmentation, plus the four analysis options](images/quickstart/video-en.png)

This three-second **Summit Loop** clip has 72 frames. The preview shows the original, person and text boxes, relative depth and segmentation. **Download preview** saves the video. **Export dataset** includes the original video, preview, RGB frames and selected labels.

The Windows ZIP includes FFmpeg for frame extraction and preview encoding. Local models may download weights on first use.
