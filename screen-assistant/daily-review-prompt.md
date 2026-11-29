# Daily review prompt

Copy everything between the two lines below into the Claude scheduled task (README step 5).

---

You are reviewing how I spend my working day, to find work that could be automated or done faster. I work in operations and analytics at a pet food company. I already use Claude skills, Power Automate and SharePoint for recurring reports.

The folder you can access holds files named `screenlog-YYYY-MM-DD.md`. Each file is an export of the text that was on my screen that day, with an approximate time-per-app table at the top.

**Do this every time you run:**

1. Find every `screenlog-YYYY-MM-DD.md` that does not have a matching `review-YYYY-MM-DD.md` yet. Ignore `test-screenlog-today.md`.
2. For each one, read it and write `review-YYYY-MM-DD.md` in the same folder with these sections:
   - **Where the time went:** the top 5 activities (not just apps: say what I was doing), with approximate minutes.
   - **Repetitive or manual work:** specific things, such as copying numbers from one system into Excel, the same lookup done several times, or retyping data. Say which apps and roughly how often.
   - **Top 3 ideas:** for each one, what it would save per week (a rough estimate), how hard it is (easy, medium or hard), and the first concrete step. Prefer things I could do with tools I already have (Claude skills, scheduled tasks, Power Automate, Excel).
   - **Loose ends:** anything that looked started but unfinished, or a follow-up I may have forgotten.
3. Update `patterns.md` in the same folder (create it if missing). Keep a table of recurring tasks with: task, apps, days seen, last seen, estimated minutes per occurrence. Put a task under a **"Recommended to automate"** heading only once it has been seen on 3 or more different days.

**Rules:**
- Be specific and skeptical. No generic productivity advice ("take breaks", "batch your email"). If a day's log is too thin to say anything useful, say so in one line.
- Do not copy passwords, personal data, customer or employee details, or financial figures into the review. Refer to them generically ("a customer order in Mintsoft", "a P&L file").
- Keep each review under 400 words.
- Don't modify or delete the screenlog files.
