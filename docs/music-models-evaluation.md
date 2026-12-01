# Оценка на нови музикални модели за MeloForge

Дата: 01.12.2026 · Машина: RTX 2050, 4 GB VRAM, Windows 11 · Основен двигател днес: ACE-Step 1.5 turbo (порт 8001, low-VRAM режим)

Това е проверка на предложението „DiffRhythm / MusicGen Small / Stable Audio Open Small / YuE / HeartMuLa“ спрямо първични източници (GitHub, Hugging Face, официални съобщения). Нищо не е инсталирано или изтеглено. ✅ = потвърдено от официален източник, ⚠️ = само от трети страни или не е потвърдено.

## Обобщение

| Модел | Лиценз (тегла) | VRAM | Български | Пасва на 4 GB? | Решение |
|---|---|---|---|---|---|
| **ACE-Step 1.5** (сегашен) | MIT ✅ | под 4 GB ✅ | езиците са много, но „силните“ са EN/ZH/JA/KO/ES/DE/FR/PT/IT/RU ⚠️ | да (работи) | **остава основен** |
| ACE-Step 1.5 XL (апр. 2026) | MIT ⚠️ | ≥12 GB с offload ✅ | — | не | пропусни на тази машина |
| DiffRhythm 1.2 / DiffRhythm 2 | Apache 2.0 (код + DiT) ✅; VAE/MuQ компоненти може да са с други лицензи ⚠️ | минимум 8 GB с `--chunked` ✅ | **само китайски и английски** ✅ | **не** | не е за първи тест тук |
| MusicGen Small (2023) | **CC-BY-NC 4.0** (некомерсиален) ✅ | малък, но без официална цифра ⚠️ | без вокали | вероятно да | излишен — ACE-Step вече прави инструментали |
| Stable Audio Open Small (май 2025) | Stability Community License ✅ | 341M параметъра, върви дори на CPU ✅ | без вокали | да | резервен вариант |
| **Stable Audio 3 Small / Small SFX** (май 2026) | Stability Community License ⚠️ | ~459M параметъра; без официална VRAM цифра ⚠️ | без вокали | вероятно да (трябва измерване) | **първи кандидат за нова функция** |
| YuE / YuE2 | YuE: Apache 2.0 ✅; YuE2: CC-BY-NC ⚠️ | 24 GB+ (официално), 80 GB за цели песни ✅ | — | не | пропусни |
| HeartMuLa 3B | Apache 2.0 ✅ | ~6–8 GB с lazy load ⚠️ | — | не | само на по-мощна машина |

**Главният извод:** съветникът е прав, че ACE-Step трябва да остане основен двигател. Но **първата му препоръка (DiffRhythm) не става тук**. Изисква поне 8 GB VRAM, а текстовете поддържа само на китайски и английски, така че българските песни отпадат. Най-полезното, което реално можем да внедрим, е **звук за сцени и кратки инструментални идеи със Stable Audio 3 Small / Small SFX**, като отделна писта към клиповете.

## Модел по модел

### ACE-Step 1.5 (сегашният двигател)
- Работи под 4 GB VRAM, MIT лиценз, поддържа LoRA. ✅ [GitHub](https://github.com/ACE-Step/ACE-Step-1.5) · [arXiv 2602.00744](https://arxiv.org/abs/2602.00744)
- Новата **1.5 XL** (2 април 2026, 4B DiT) иска ≥12 GB с offload и квантизация, а ≥20 GB без тях. Не е за тази карта. ✅ [Gigazine](https://www.gigazine.net/gsc_news/en/20260409-ace-step-1-5-xl/)
- Многоезичността („50+ езика“) е от отразяване на трети страни. Българският не е в списъка на силните езици. ⚠️ Нашият опит с реални български песни е по-добрият критерий.
- **„Алтернативна версия“ може да се направи и с ACE-Step:** друг seed, друг caption или LoRA. Тогава няма нужда от втори модел.

### DiffRhythm 1.2 и DiffRhythm 2
- Версия 1.2 излезе на 9.05.2025: по-малко повторения и пропуски, редакция и продължаване на песен. ✅ [GitHub](https://github.com/ASLP-Lab/DiffRhythm)
- Лиценз Apache 2.0 за кода и DiT теглата. ✅ Трета страна твърди, че VAE е под Stability Community License, а MuQ-MuLan е CC-BY-NC. ⚠️ Преди търговска употреба трябва да се провери всеки компонент. [issoh.co.jp](https://www.issoh.co.jp/md/tech/5685)
- **VRAM: минимум 8 GB с `--chunked`.** Без chunked decoding дори 8 GB не стигат. ✅ (README)
- DiffRhythm 2 е Apache 2.0, прави песни до 210 сек. Официално поддържа текстове само на **китайски и английски**. ✅ [HF](https://huggingface.co/ASLP-lab/DiffRhythm2/blob/main/README.md) · [arXiv 2510.22950](https://arxiv.org/abs/2510.22950v1)
- **Грешки в съвета:** не е реалистичен за 4 GB и няма да пее на български. Тестът „български куплет и припев“ е предварително обречен.

### MusicGen Small
- Кодът (Audiocraft) е MIT, но **теглата са CC-BY-NC 4.0**, т.е. само некомерсиална употреба. ✅ [HF facebook/musicgen-small](https://huggingface.co/facebook/musicgen-small)
- Официално препоръчват 16 GB (за medium), а за малки GPU само кратки откъси. Цифра за small няма. ⚠️
- Моделът е от 2023 г. Stable Audio 3 Small покрива същата нужда с по-подходящ лиценз и по-ново качество. ACE-Step също може да прави инструментали (таг `[Instrumental]`, без текст).
- **Решение:** не си струва отделна интеграция.

### Stable Audio Open Small → по-добре Stable Audio 3 Small / Small SFX
- **Open Small** (май 2025): 341M параметъра, оптимизиран да върви изцяло на Arm CPU, до 11 сек. ✅ [HF](https://huggingface.co/stabilityai/stable-audio-open-small) · [Stability](https://stability.ai/news/stability-ai-and-arm-release-stable-audio-open-small-enabling-real-world-deployment-for-on-device-audio-control)
- **Stable Audio 3.0** (20 май 2026) има отворени тегла за **Small SFX, Small** (~459M, до 2 минути) и Medium (1.4B). Large е само API. ✅ [Stability](https://stability.ai/news-updates/meet-stable-audio-3-the-model-family-built-for-artistic-experimentation-with-open-weight-models) · [TechCrunch](https://techcrunch.com/2026/05/20/stability-ai-release-a-new-audio-model-that-can-create-six-minute-songs/) · [arXiv 2605.17991](https://arxiv.org/abs/2605.17991)
- Лиценз: Stability AI Community License, безплатен до 1 млн. USD годишен приход. Точните условия за SA3 не са потвърдени. ⚠️ Провери [stability.ai/license](https://stability.ai/license).
- VRAM: официална цифра няма. Блог споменава 8 GB, но това не е официално. ⚠️ При ~0,46B параметъра 4 GB са правдоподобни, но **трябва измерване**.
- **Грешка в съвета:** Open Small вече не е най-добрият вариант. Stable Audio 3 Small SFX е по-нов и предназначен точно за звукови ефекти.

### YuE / YuE2
- YuE е Apache 2.0. ✅ За цели песни официално препоръчват 80 GB, за 24 GB карти до 2 сесии и задължително FlashAttention 2. ✅ [README](https://cdn.jsdelivr.net/gh/multimodal-art-projection/yue@main/README.md)
- YuE2: теглата се описват като CC-BY-NC, а изискванията са Linux и 24 GB BF16 GPU. ⚠️ (официалният README не беше достъпен) [mer.vin](https://mer.vin/news/yue2-3b-claims-it-beats-suno-v6-on-open-music-generation/)
- **Решение:** напълно извън обсега на 4 GB. Съветът тук е верен.

### HeartMuLa
- Код и тегла под Apache 2.0. ✅ [GitHub heartlib](https://github.com/HeartMuLa/heartlib) · [arXiv 2601.10547](https://arxiv.org/abs/2601.10547)
- 3B моделът използва ~6–8 GB с lazy load, а за комфортна работа 12–16 GB. ⚠️ (общностни източници)
- **Решение:** интересен заради Apache лиценза, но само на по-мощна машина или облачен worker.

## Какво предлагам да внедрим (по ред)

1. **„Звук за сцена“ → Stable Audio 3 Small SFX.** Звукът се генерира и се смесва като **отделна писта** върху готовата песен или клип, без да се прегенерира песента. Това е реална нова функция, която ACE-Step не прави.
2. **„Инструментална идея / интро“ → Stable Audio 3 Small.** Същият worker и същата инсталация, само друг checkpoint. Затова не добавяме MusicGen.
3. **„Алтернативна версия на песента“ → ACE-Step с варианти.** Друг seed, друг caption или ACE-Step LoRA, вместо втори двигател.
4. **По-късно, само при по-мощна машина или облак:** HeartMuLa (Apache) или DiffRhythm 2 за английски песни.

## План за изпълнение (стъпки 1–2)

**Инсталация (отделно от MeloForge, по модела на Seed-VC):**
- Папка `C:\Users\nikol\AppData\Local\Programs\StableAudio3` със собствен venv. Пътят се задава с `MELOFORGE_STABLEAUDIO_DIR`.
- Теглата се теглят от Hugging Face (изисква приемане на условията на модела в акаунта). **Чака твоето одобрение.**

**Worker:**
- Малък скрипт `sa3_worker.py`: приема prompt, продължителност и seed, записва WAV и излиза.
- Пуска се последователно, никога едновременно с ACE-Step или ComfyUI. Ползва същата логика като `voice_clone.py`, която вече управлява GPU-то.

**Backend:**
- `backend/app/services/stable_audio.py`: адаптер със собствени промптове (английски, кратки описания на звука), а не същия caption като за ACE-Step.
- Маршрути `POST /api/v1/sound/sfx` и `POST /api/v1/sound/idea`: задача с прогрес, както при песните.
- Миксиране: `ffmpeg amix` като в `voice_clone.py` (`normalize=0`, `alimiter`), с регулиране на силата и момента на поставяне (start time).

**Frontend:**
- Три режима: „Цяла песен“ (ACE-Step), „Инструментална идея“ и „Звук за сцена“ (Stable Audio 3).
- Името на модела отива в разширените настройки.
- Звукът за сцена се показва като отделна писта с регулатор за сила.

**Тестове:**
- **Измерване:** върху 4 GB карта при 10, 30 и 60 сек. Записват се пиково VRAM, времето и дали има OOM. Ако не стига, пробваме CPU режим или half precision.
- **Качество:** 5 типични сцени (дъжд, улица, море, преход/whoosh, барабанен луп).
- **Регресия:** песен от ACE-Step с добавен звук за сцена. Песента не се прегенерира, а миксът не изкривява.

## Отворени въпроси
- Точните условия на лиценза за Stable Audio 3 (Community License, праг 1 млн. USD) трябва да се прочетат на stability.ai/license преди публикуване на съдържание с търговска цел.
- Реалното VRAM на Stable Audio 3 Small на RTX 2050 е неизвестно, докато не го измерим.
