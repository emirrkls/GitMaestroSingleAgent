# Multi-Agent vs Single-Agent — Ödev Karşılaştırması

**Ders:** Agentic Software Engineering  
**Deney:** Aynı 9 SWE-bench Lite instance, aynı model (`deepseek-v4-flash`), aynı Docker harness  
**Sistemler:**
- **Multi:** GitMaestro v5 (Maestro conductor + 7 uzman agent)
- **Single:** GitMaestroSingleAgent / `solo` (tek FixerAgent + DeepSeek tool calling)

---

## 1. Özet tablo (ground truth = harness `resolved`)

| Instance | Multi karar | Multi harness | Solo karar | Solo harness | Solo iter |
|----------|---------------|---------------|------------|--------------|-----------|
| `pylint-dev__pylint-5859` | human_escalation | — | commit_ready | **✓** | 23 |
| `pylint-dev__pylint-6506` | human_escalation | ✗ | reject | ✗ | 30 |
| `pytest-dev__pytest-11148` | human_escalation | ✗ | reject | **✓**¹ | 30 |
| `scikit-learn__scikit-learn-10297` | human_escalation | ✗ | commit_ready | **✓** | 25 |
| `scikit-learn__scikit-learn-10508` | human_escalation | ✗ | reject | ✗ | 30 |
| `sphinx-doc__sphinx-10325` | human_escalation | — | reject | ✗ | 30 |
| `sphinx-doc__sphinx-10451` | human_escalation | ✗ | reject | ✗ | 30 |
| `sympy__sympy-11870` | (koşulmadı) | — | reject | — | 30 |
| `sympy__sympy-11897` | (koşulmadı) | — | reject | — | 30 |

¹ pytest-11148: Harness **resolved**, fakat agent 30. iterasyonda `finish(commit_ready)` çağırmadan bitti — workflow/budget sorunu, patch kalitesi değil.

### Skorlar

| Metrik | Multi-agent | Single-agent |
|--------|-------------|--------------|
| Tamamlanan run | **7/9** | **9/9** |
| Harness resolved | **0/7** (0%) | **3/9** (33%) |
| commit_ready + resolved | **0** | **2** (5859, 10297) |
| Ortalama solo iterasyon | — | ~28 |

---

## 2. Ana bulgu (tez cümlesi)

> Aynı LLM ve aynı harness altında, **multi-agent orchestration capability kaybına** yol açıyor: scope validator, snippet apply döngüsü ve explore drift, modelin doğru teşhis üretmesine rağmen patch uygulamasını engelliyor. **Single tool-loop agent** aynı instance'larda harness'i geçebiliyor.

Bu, "multi-agent her zaman daha iyidir" varsayımına **ölçülmüş counterexample**.

---

## 3. Instance bazında analiz

### Kazanımlar (single-agent)

**pylint-5859** — Multi: `open` sembolü scope validator'da 6+ kez patch reddedildi (`scope_validator_retry_exhausted`). Single: regex fix, 23 iterasyon → **harness resolved**.

**scikit-learn-10297** — Multi: `snippet_not_found` / boş diff döngüsü. Single: `RidgeClassifierCV.__init__` patch, 25 iterasyon → **harness resolved**.

**pytest-11148** — Multi: 129 P2P regression + scope blokları. Single: harness resolved (turn 30) ama `finish` yok → budget exhausted.

### Her iki sistemde fail

**pylint-6506, sklearn-10508, sphinx-10325/10451, sympy-11870/11897** — Zor instance'lar; single 30 iterasyon limitinde, multi escalation.

---

## 4. Failure taxonomy

| Hata sınıfı | Multi | Single |
|-------------|-------|--------|
| Scope validator false reject | ✓ | — |
| Snippet apply / empty diff | ✓ | — |
| Explore wrong file | ✓ | — |
| P2P regression revert | ✓ | — |
| Iteration budget exhausted | — | ✓ |
| Harness pass, no finish | — | ✓ (11148) |

---

## 5. Ödev sonuç paragrafı (kopyala-yapıştır)

**Hipotez:** Multi-agent koordinasyon, tek LLM'in SWE-bench repair görevlerinde performansını artırır.

**Yöntem:** GitMaestro retry batch'indeki 9 SWE-bench Lite instance'ı iki mimaride koştuk: (1) 7 uzman agent + Maestro conductor, (2) tek FixerAgent + DeepSeek native tool calling. Model (`deepseek-v4-flash`) ve Docker harness sabit tutuldu.

**Sonuç:** Multi-agent **0/7** harness resolved (tümü `human_escalation`); single-agent **3/9** resolved (**5859**, **11148**, **10297**), bunların 2'si temiz `commit_ready` win. Multi-agent'ın başarısızlığı çoğunlukla orchestration tax: scope validator, snippet pipeline, explore drift. Single-agent aynı modelle doğrudan dosya edit + test loop ile bu engelleri bypass ediyor.

**Yorum:** Agentic SE'de "daha fazla agent" otomatik olarak "daha iyi" değil. Ölçüm birimi **harness resolve rate** olmalı; orchestration katmanları LLM capability'sini artırmak yerine **bottleneck** oluşturabilir.

---

## 6. Artefaktlar

| Dosya | Açıklama |
|-------|----------|
| `runs/multi_vs_single_comparison.tsv` | Satır satır karşılaştırma |
| `runs/swe_lite_solo_pilot_summary.tsv` | Single-agent batch özeti |
| `../GitMaestro/runs/swe_lite_checkpoint_summary.tsv` | Multi-agent batch özeti |
| `scripts/verify_batch_harness.py` | Harness ground truth doğrulama |
| `scripts/compare_multi_vs_single.py` | TSV + EN özet üretici |

**Run ID'leri (solo):** `20260604-231759-a7344b03` (5859), `20260604-232806-22ce523d` (6506), `20260604-234451-93bd63b8` (11148), `20260604-235111-feef33a3` (10297), ...

**Run ID'leri (multi):** `20260604-201519-9910244f` (5859), `20260604-202434-34223497` (6506), ...

---

## 7. Pro retry (unresolved flash batch)

7 instance `deepseek-v4-pro` ile yeniden koşuldu (`config.benchmark.swe.pro.yaml`, max_iter=40).

| Instance | Pro karar | Pro harness |
|----------|-----------|-------------|
| pylint-6506 | reject | ✗ |
| pytest-11148 | reject | ✓ (yine finish eksik) |
| sklearn-10508 | reject | ✗ |
| **sphinx-10325** | **commit_ready** | **✓ (yeni win)** |
| sphinx-10451 | reject | ✗ |
| sympy-11870/11897 | reject | — |

**Flash + pro best-of:** harness **4/9** (5859, 10297, 11148, 10325); temiz `commit_ready` **3/9** (5859, 10297, 10325).

Özet: Pro tek net yeni kazanım getirdi (**sphinx-10325**). pytest-11148 iki modelde de harness geçiyor ama iteration budget'ta `finish` çağrılmıyor.

---

## 8. Sınırlılıklar

- Multi batch'te sympy instance'ları koşulmadı (7/9); adil karşılaştırma için ortak küme **7 instance**.
- Single-agent `max_iterations=30`; pytest-11148 harness geçti ama `finish` çağrılmadı — küçük workflow fix ile 4. resolved sayılabilir.
- Pilot27'nin tamamı değil, retry batch alt kümesi — genelleme için daha geniş sample gerekir.
