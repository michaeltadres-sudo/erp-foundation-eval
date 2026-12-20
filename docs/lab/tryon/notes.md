# Virtual try-on research: FASHN VTON 1.5 and alternatives (19 Dec 2026)

Research only. No account made, nothing paid, no paid API called.

## 1. FASHN VTON v1.5 (open model)
- Repo: https://github.com/fashn-AI/fashn-vton-1.5 (code Apache-2.0). Weights: https://huggingface.co/fashn-ai/fashn-vton-1.5 (Apache-2.0, ~2 GB, 972M params, appeared ungated).
- Inputs: person photo + garment photo (model photo or flat-lay); categories tops / bottoms / one-pieces only. Output 576x864 (lower than 1K+ models).
- Model card claims it preserves "cultural garments (e.g., hijabs)". Nothing said about children.
- Performance (model card): ~5 s per image on H100, ~8 GB VRAM, bf16 on Ampere+ (RTX 30xx/40xx, A100, H100). Default 30 steps (20 fast / 50 quality).
- LICENCE CATCH: pipeline.py always runs `FashnHumanParser` on the person and garment, even in maskless mode
  (https://github.com/fashn-AI/fashn-vton-1.5/blob/HEAD/src/fashn_vton/pipeline.py). The parser
  (https://github.com/fashn-AI/fashn-human-parser) "inherits the NVIDIA Source Code License for SegFormer", whose s.3.3 says
  the work and derivatives "only may be used ... non-commercially", i.e. "for research or evaluation purposes only"
  (https://github.com/NVlabs/SegFormer/blob/master/LICENSE). So the as-shipped pipeline is fine for an evaluation trial,
  but commercial use / reselling needs the parser replaced by a commercially licensed one (then re-tested) or a legal review.
  Not a legal conclusion.
- Keeping a full copy / running anywhere: yes for code+weights (Apache-2.0, files downloadable); no account required at run time.
  The parser weights download from Hugging Face on first run (cache them locally to stay offline).

## 2. Hosted FASHN API
- Pricing (https://fashn.ai/pricing, https://fashn.ai/products/api): $0.075/credit, min purchase $7.50 (100 credits), credits expire after 12 months, non-refundable; failed requests not charged.
  Try-On v1.6 = 1 credit/image ($0.075); Try-On Max = 1-3 credits ($0.075-0.225). Hosted model is v1.6/Max, not the open 1.5.
- Data (https://docs.fashn.ai/api-overview/data-retention-privacy): no training on customer content unless opt-in; base64 inputs deleted when request ends (1-day backstop);
  outputs deleted after 3 days (base64 outputs 60 min); request records (params + submitted URLs) NOT deleted automatically, no delete endpoint (email legal@fashn.ai).
  Processed by subprocessors.
- Terms (https://fashn.ai/legal/terms-of-service): direct users must be 18+; a business offering it to end users is responsible for lawful use incl. parental/guardian consent;
  bans content that exploits/harms minors and deceptive media of real people without consent.

## 3. Cost arithmetic (self-hosting)
Measured time exists only for H100 (5 s). Consumer-GPU times below are MY ESTIMATES, to be measured in the trial:
RTX 4090 ~10 s, RTX 3090/A5000 ~15-18 s, L4 ~25 s, A10 ~15 s.

(a) Rented GPU by the hour (prices read 19 Dec 2026):
- RunPod RTX 4090 community $0.34/h (secure $0.89/h). 3600/10 = 360 img/h -> $0.00094/img.
  100 img = 1000 s = 0.28 h -> $0.09 compute (but ~1 h minimum in practice incl. setup -> ~$0.34); 1000 img = 2.78 h -> $0.94 (+0.5 h setup ~ $1.11).
- RunPod RTX A5000 24GB community $0.16/h. ~18 s -> 200 img/h. 100 img = 0.5 h -> $0.08; 1000 img = 5 h -> $0.80.
- Vast.ai RTX 3090 median $0.245/h (min $0.143). ~15 s -> 240 img/h. 100 = 0.42 h -> $0.10; 1000 = 4.17 h -> $1.02.
- Vast.ai RTX 4090 median $0.46/h. 1000 img = 2.78 h -> $1.28.
  Source: RunPod and Vast.ai live price lists (runpod.io/pricing, console.vast.ai bundles via data provider).
  Note: Vast.ai and RunPod "community" machines belong to third-party hosts: OK for stock photos, not for real customer photos.
(b) Serverless, per second (Modal, https://modal.com/pricing): L4 $0.000206/s, A10 $0.000275/s, H100 $0.001192/s; Starter plan includes $30/month compute.
- L4: 25 s x 0.000206 = $0.00515/img -> 100 = $0.52, 1000 = $5.15.
- A10: 15 s x 0.000275 = $0.0041/img -> 100 = $0.41, 1000 = $4.13.
- H100: 5 s x 0.001192 = $0.0060/img -> 100 = $0.60, 1000 = $5.96.
  Plus cold starts (model load each new container) and small CPU/RAM charges. A 1000-image test fits inside the $30 monthly included compute.
(c) FASHN API: 100 img = $7.50; 1000 img = $75 (v1.6); Try-On Max up to $22.50 / $225.
(d) Buying a GPU: RTX 4060 Ti 16GB listed 25,500 EGP at Compumarts (search result excerpt). Whole PC around it: my estimate 45,000-65,000 EGP.
  At an ASSUMED ~50 EGP/USD, 60,000 EGP ~ $1,200 = ~16,000 images at the FASHN API price; vs a rented GPU (~$0.001/img) it never pays back on compute alone.
  Its real value: photos never leave Egypt / the shop, works offline. Speed on a 4060 Ti unmeasured (likely ~20-30 s/img).

## 4. Alternatives
- Qwen-Image-Edit-2511 (Apache-2.0, https://huggingface.co/Qwen/Qwen-Image-Edit-2511) + FoxBaze try-on LoRA (Apache-2.0, alpha,
  https://huggingface.co/FoxBaze/Try_On_Qwen_Edit_Lora_Alpha). Commercial licences, multi-garment, but 20.4B params (~57 GB files):
  needs a 48-80 GB GPU (e.g. RunPod A100 80GB community $1.19/h) or quantisation; LoRA is alpha, trained on the older Qwen-Image-Edit; speed undocumented.
- Google virtual-try-on-001 (hosted): $0.06/image (https://cloud.google.com/model-garden/pricing). Has a person-generation setting with ALLOW_ADULT vs ALLOW_ALL (children)
  (https://docs.cloud.google.com/gemini/platform/reference/rest/Shared.Types/PersonGeneration). BUT the model page says deprecated 14 Sep 2026, retirement 15 Mar 2027
  (https://docs.cloud.google.com/gemini/platform/models/vto/virtual-try-on-001) -> do not build on it; Gemini image models listed as supported instead (prices not checked).
- Avoid for commercial: CatVTON, IDM-VTON, OOTDiffusion (CC BY-NC-SA), Leffa (grey area: research-only training data)
  (comparison table: https://fashiolabs.com/blog/open-source-virtual-try-on-compared, a vendor blog; licences cross-checked only for FASHN and Qwen).

## 5. Privacy / legal flags (notes, not legal conclusions)
- Egypt PDPL 151/2020 (summary page https://research.lawlab.africa/egypt/, search excerpt): Executive Regulations PM Decree 816 of 1 Nov 2025, compliance deadline 1 Nov 2026;
  children's data always sensitive; licence/permit from the Personal Data Protection Center; transfer/storage abroad needs adequate protection AND a Center licence/permit;
  DPO; 72-hour breach notice. Any cloud GPU or API outside Egypt = cross-border transfer of customer photos.
- Customer face/body photos = personal data; children's photos = sensitive data, plus FASHN's parental-consent clause.
- FASHN keeps request records with submitted URLs indefinitely -> use base64 or short-lived signed URLs if ever used.

## 6. Recommendation for first trial (fake/stock photos only, adults only)
- Step 0 ($0): CPU smoke test in the existing lab on 2-3 images, only to check installation (slow).
- Step 1: self-host FASHN VTON 1.5 on a rented RunPod RTX 4090 (community, $0.34/h) with stock/AI-generated adult model photos and our own garment flat-lays
  (include hijab and modest dresses). Kids' garments: test as flat-lay garment only; no child photos in the trial.
  Measure s/image, quality, hijab preservation. Expected spend ~$1-2 (about 3-5 GPU-hours).
- Number to approve: $10 one-time top-up (RunPod minimum top-up not verified; unused balance stays as credit).
- Before any commercial use: replace the human parser (non-commercial licence), legal review of PDPL licensing, consent flow.
