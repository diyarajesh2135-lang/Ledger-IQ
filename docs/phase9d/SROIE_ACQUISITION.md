# SROIE acquisition and annotation note

The official ICDAR Robust Reading Competition page describes SROIE as scanned receipts and notes that sensitive fields were blurred to address potential privacy concerns [1]. Its task page describes a 1,000-image corpus split into 600 `trainval` images and 400 test images. OCR annotations contain word-level boxes and transcripts; key-information annotations include `company`, `date`, `address`, and `total` [2]. These are not labels for invoice number, subtotal, tax components, or currency, so those fields cannot be scored against SROIE annotations without additional authorized ground truth.

The official download page currently says that portal registration is required to access the download section; the public page describes registration as an expression of interest [3]. The visible official pages do not state a dataset redistribution license or broad reuse grant. A registration gate is not evidence of unrestricted reuse. This project therefore does not download from unofficial mirrors, bundle SROIE, redistribute images, or claim that data acquisition conditions have been satisfied. Use only a copy obtained through an authorized account after reviewing the portal’s current terms. No registration was submitted and no gated file was accessed in this task.

No SROIE files or RRC credentials were present in the workspace. Under the Phase 9D fallback, the experiment uses the existing project’s deterministic OpenCV invoice smoke-test recipe plus separately labelled, controlled synthetic degradation cases. Those cases can validate software behavior and illustrate metric calculations; they do **not** establish real-world OCR accuracy.

## References

[1]: https://rrc.cvc.uab.es/?ch=13 "ICDAR 2019 SROIE challenge overview"
[2]: https://rrc.cvc.uab.es/?ch=13&com=tasks "ICDAR 2019 SROIE tasks and annotations"
[3]: https://rrc.cvc.uab.es/?ch=13&com=downloads "ICDAR 2019 SROIE downloads and registration notice"
[4]: https://rrc.cvc.uab.es/?com=contestant "Robust Reading Competition participant portal"
