# Screen assistant: setup guide (Windows)

**What this does:** Screenpipe records the text on your screen, stored only on your laptop. Each morning a small script turns yesterday's recording into a readable text file in a folder. Shortly after, a Claude scheduled task reads that file and writes a review: where your time went, what was repetitive, and what could be automated.

```
Screenpipe (records all day)
   -> export-screen-log.ps1 (every morning ~08:15, writes screenlog-YYYY-MM-DD.md)
      -> Documents\ScreenLog folder
         -> Claude scheduled task (~08:40, writes review-YYYY-MM-DD.md + patterns.md)
```

**Time needed:** about 45 minutes, then 2 weeks of letting it run.

---

## Before you start: two things to check

1. **Screenpipe's price.** The Windows app appears to be a **one-time paid license (sources say roughly $300-400)**. Check the current price at screenpi.pe. There is also a free open-source command-line version, but it is more technical to install. Decide whether you or Nutriment pays before going further.
2. **IT approval covers both parts.** Make sure IT approved two things: (a) installing Screenpipe, and (b) **Claude reading what was on your screen** (customer, financial and HR data will be in the logs). The second point is the one people forget to ask about.

---

## Step 1: Install Screenpipe

1. Go to **screenpi.pe** and download the **Windows** installer.
2. Run the installer and open Screenpipe. Accept the permissions it asks for.
3. In Screenpipe's **settings**:
   - **Turn off audio recording.** Meetings capture other people's voices, which raises consent issues. The export script ignores audio anyway.
   - Add **ignored windows/apps** for anything sensitive: your password manager, banking, HR or payroll systems, and personal chats.
4. **Check it's running:** open your browser and go to `http://localhost:3030/health`. You should see a short line of text containing `"status"`. If the page doesn't load, Screenpipe isn't running.

## Step 2: Create the folders and save the script

1. Open **File Explorer** -> **Documents**. Create two new folders:
   - `ScreenAssistant` (the script goes here)
   - `ScreenLog` (daily logs and Claude's reviews go here)
2. Open `export-screen-log.ps1` in this GitHub folder and click the **Raw** button. Select all the text (`Ctrl+A`) and copy it (`Ctrl+C`).
3. Open **Notepad**, paste (`Ctrl+V`), then **File -> Save As**:
   - Folder: `Documents\ScreenAssistant`
   - File name: `export-screen-log.ps1`
   - Save as type: **All files (\*.\*)** (otherwise Notepad adds `.txt`)
   - Click **Save**.

   *(Copy-pasting avoids Windows blocking a "downloaded from the internet" script.)*

## Step 3: Test it (once Screenpipe has run for an hour or so)

1. Press the **Windows key**, type **PowerShell**, and open **Windows PowerShell**.
2. Paste this line and press **Enter**:

   ```
   powershell -NoProfile -ExecutionPolicy Bypass -File "$env:USERPROFILE\Documents\ScreenAssistant\export-screen-log.ps1" -Test
   ```

3. What you should see:
   - **`TEST: wrote ...test-screenlog-today.md`**: it worked. Open that file in `Documents\ScreenLog` and check it looks sensible. **Check also that nothing you excluded in step 1 shows up.**
   - **`ERROR: Screenpipe is not reachable`**: Screenpipe isn't open. Start it and try again.
   - **An error mentioning `403` or `Forbidden`**: your Screenpipe version needs an API key. Find the **API key** in Screenpipe's settings. Then press the Windows key, type **"environment variables"**, and open **"Edit environment variables for your account"**. Click **New...**, set Name to `SCREENPIPE_LOCAL_API_KEY` and Value to the key, click OK, then **close and reopen PowerShell** and run the test again.
   - **Anything else**: copy the red error text and send it to me.

## Step 4: Run the export automatically every morning

1. Press the **Windows key**, type **Task Scheduler**, and open it.
2. In the right panel, click **Create Basic Task...**
   - Name: `ScreenLog export` -> **Next**
   - Trigger: **Daily** -> **Next** -> Start: tomorrow at **08:15** -> **Next**
   - Action: **Start a program** -> **Next**
   - Program/script: `powershell.exe`
   - Add arguments (replace `YOURNAME` with your Windows user folder name, which you can see in File Explorer under `C:\Users`):
     ```
     -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "C:\Users\YOURNAME\Documents\ScreenAssistant\export-screen-log.ps1"
     ```
   - **Next** -> tick **"Open the Properties dialog..."** -> **Finish**
3. In the Properties window, open the **Settings** tab and tick **"Run task as soon as possible after a scheduled start is missed"**. This makes it catch up if your laptop was off at 08:15. Click **OK**.
4. Test it: right-click the task in the list -> **Run**. Then check `Documents\ScreenLog\export-log.txt`; the last line should say `Done.`

The script only writes **finished days**. It fills in any of the last 7 days that are missing, so weekends and days off are handled automatically. Logs older than 30 days are deleted automatically, and Claude's reviews are kept.

## Step 5: Create the Claude scheduled task

1. Open the **Claude desktop app** -> **Cowork** -> **Scheduled** (or "Scheduled tasks") -> **New task**. Menu names may differ slightly.
2. **Prompt:** paste the text from [`daily-review-prompt.md`](daily-review-prompt.md) (everything between the two lines).
3. **Schedule:** weekdays at **08:40** (after the export has run).
4. **Folder:** choose `Documents\ScreenLog`. This turns on **"Require this computer"**, so the task only runs while your laptop is awake and the Claude app is open.
5. Save, then use **Run now** once to test. After a minute or two, a `review-YYYY-MM-DD.md` file should appear in `Documents\ScreenLog`.

**If there is no folder option:** Anthropic's help pages say the local-folder option is only offered when your organization's Claude admin has **Computer access** turned on. Either ask the admin to enable it, or tell me and I'll switch the setup so logs go to a OneDrive/SharePoint folder and a cloud scheduled task reads them through the Microsoft 365 connector. That version also runs when your laptop is off.

## Step 6: Judge it after 2 weeks

Open `patterns.md` and ask yourself: **did it point out at least one thing worth automating that I didn't already know about?**
- **Yes:** keep it, and the next step is building that automation.
- **No:** uninstall Screenpipe, delete the Task Scheduler task and the Claude scheduled task, and delete the `ScreenLog` folder. Don't keep a screen recorder running "just in case".

---

## Settings you can change

You can change these by editing the top of `export-screen-log.ps1` in Notepad:

| Setting | Default | What it does |
|---|---|---|
| `$OutputFolder` | `Documents\ScreenLog` | Where logs are written |
| `$KeepDays` | 30 | Logs older than this are deleted |
| `$ExcludeApps` | password managers | Apps or windows never written to the log |
| `$MaxCharsPerDay` | 150000 | Caps each day's file (~40k tokens) so the review stays quick |

**Privacy summary:** screen recordings stay on your laptop in Screenpipe. The daily text files stay in your Documents folder. During the review, Claude (under Nutriment's Claude plan) reads the text file. Audio and keystrokes are never exported.
