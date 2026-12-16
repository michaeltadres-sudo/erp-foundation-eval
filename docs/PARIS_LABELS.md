# F3 Bulk barcode labels

One label per piece, for each variant of a submitted **Purchase Receipt**, **Purchase Invoice (update stock)** or **Stock Entry (Material Transfer)**.
Label: item name, colour, size, barcode (EAN-13 if the stored value is 13 digits with a valid check digit, otherwise Code128, exactly as stored on the Item),
**selling** price from the price list of the branch's POS Profile, optional season (Item attribute named like "Season", or an `Item.paris_season` field if one is added).

## How to print
* Page (phone or desktop browser, signed in): `/api/method/paris_erp.labels.print_labels?doctype=Purchase Receipt&name=<doc>&size=40x30`
  then press **Print**. `size` = `40x25` (default), `40x30`, `38x25`, `50x30`, or custom `WxH` in mm (20-120 x 15-100), or `width=45&height=28`.
* Preview as JSON: `paris_erp.labels.label_rows` (same arguments).
* Desk: open the document, Print, choose print format **PARIS Labels PR / PI / ST**; add `&label_size=40x30` to the print URL for another size.
* A stock transfer prints for the **receiving** warehouse (its price list); labels of items without a barcode are not printed (listed on the page); items without a
  selling price print without a price (listed).  At most 3000 labels per print.

## Rules
* Buying price is never read or printed (only `price_list_rate` of a selling-only price list; no valuation / purchase rate field is touched).
* Branch scope: a branch-restricted user prints a document only when every label warehouse is one of his own branches; otherwise refused. Draft, cancelled,
  return documents, a Purchase Invoice without update stock, other Stock Entry types and other doctypes are refused.
* No driver-specific code: the page sets `@page { size: W mm H mm; margin: 0 }`, one label per page; printing is the browser print dialog.

## Xprinter: setting the label size (D-079; model and roll size not yet known)
Presets for the owner's printer: **40x25 mm** and **40x30 mm**; any other roll: custom size. Check the real roll size (measure the label, not the backing paper) and pick the same one.
1. Install the Xprinter driver for the model (Windows) or add it in CUPS (Linux / Android print service app). On Windows: Settings > Printers > Xprinter > Printing preferences
   > Page Setup / Paper: create a **user-defined paper size** with the label width and height in mm (e.g. 40 x 25), orientation portrait, then run the printer's **label calibration** (feed button, or the driver's "Auto detect / calibrate" action) so it finds the gap.
2. Open the label page in Chrome / Edge. In the print dialog: Destination = the Xprinter; **Paper size** = the user-defined size from step 1 (it must equal the size picked on the page);
   **Margins = None**; **Scale = 100 %** (not "fit to page"); turn **Headers and footers off**; Background graphics on.
3. Print one label first; if the barcode is cut or the label is shifted, check that paper size and page size are identical, then recalibrate.
4. On a phone: use the printing app of the printer (or the Android "Xprinter" print service), same rules: paper size = label size, no margins, 100 %.
