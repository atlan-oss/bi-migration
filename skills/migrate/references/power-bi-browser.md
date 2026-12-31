# A Power BI report through the person's own browser

For someone who may view a report but not read its definition, or where no sign-in window can open. It needs a browser that you can use here. Don't assume
that one is installed or signed in.

Ask first, and wait for a yes: "Power BI doesn't let me read this report directly. May I use your signed-in browser to download it to this project? The file can
hold rows of its data." On a no, stop: ask for the file or its owner. Never use this way to get around a refusal or a download that is switched off.

| What the download offers | Report | Formulas | |
|---|---|---|---|
| **A copy of your report and data (.pbix)** | yes | yes | Holds the model's rows. Reading it needs `pbix` in step 1 of the skill |
| **A copy of your report with a live connection (.pbix)** | yes | no | The formulas are in the model it connects to: see below |

1. **Open only this report,** and check that its title is the one they mean. Then **File**, **Download this file**. Download once, and don't click through its
   pages: the file has them all.
2. **`MIGRATE read <the file>`**, with the path it was saved to. A `(3)` that the browser added to the name says nothing about which report it is.
3. **No formulas in it?** Open the model from the report, with **View semantic model**, and stay in **Viewing**. Where **TMDL view** is offered, copy each
   table's definition into a file of its own, in one folder: `<table>.tmdl`. Then `MIGRATE read <the file> --model <that folder>` reads the pages from the one and the formulas from the
   other. Without the file, `MIGRATE read <that folder>` reads the formulas alone, and its numbers come without tiles: say so. Where it isn't offered, ask the model's owner for a copy with the formulas.
4. **A query window in the browser can add to what is there.** Clear only what you typed there yourself, read back what it holds before you run anything, and change nothing in the report or its model.

When they can't open the report at all, only its owner can help: name what to ask for, access to the report or a copy of it.
