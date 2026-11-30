# Related Work (surveyed 2026-11-30)

## Closest systems
- LabOS: The AI-XR Co-Scientist (Stanford/Princeton, arXiv 2510.14861, Oct 2025).
  XR glasses + lab-specific VLM watch the procedure and flag errors in real time. Large server model (235B),
  reported >90% error detection. Lab prototype.
- Viture Helix + NVIDIA (announced AWE 2026). Display-free safety glasses, voice feedback, checks actions against SOPs,
  logs compliance. Streams first-person video to cloud/edge models. Enterprise shipments planned early 2027;
  wet-lab trials with Stanford/Princeton; plans for pharma manufacturing.
  https://www.wareable.com/wearable-tech/viture-helix-ai-enterprise-smart-glasses-awe-2026-announcement

## Datasets / procedural understanding
- FineBio (arXiv 2402.00293): fine-grained egocentric video of biology experiments; steps vs atomic operations.
- BioVL-QR (arXiv 2404.03161): egocentric biochemistry videos; Micro QR codes to tell look-alike objects apart.
- EgoOops (arXiv 2410.05343): mistake detection from egocentric video referring to procedural text.
- CaptainCook4D (NeurIPS 2024 D&B): error recognition in procedural tasks (kitchen domain).

## PPE / safety monitoring
- YOLOv5-based lab PPE monitoring (Sensors 2022, 22(22):8820): mask, gloves, lab coat, goggles.
- Chemist Eye (arXiv 2508.05148): small VLMs (LLaVA-7B, LLaVA-Phi3) for lab safety incl. lab-coat detection.

## On-device / local inference
- OpenGlass (ACL 2026 demo): glasses capture, nearby consumer device runs local multimodal model; avoids cloud upload/latency.

## Our gap
Offline + integrated (PPE, reagent, protocol) + deterministic auditable verdicts + non-visual feedback studied with users.
