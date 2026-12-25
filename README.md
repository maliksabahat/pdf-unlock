# PDF Unlock — local web UI

Password-protected PDF ka 6-digit PIN recover karne ke liye chhota sa local tool.
Upload, crack aur download — sab aapke computer par (`127.0.0.1`) hota hai.

> ⚠️ Sirf us PDF par use karein jo aapki ho ya jise test karne ki aapko ijazat ho.

## Chalane ka tareeqa

Sabse aasan: **`run.bat`** par double-click karein. Ye virtual environment banayega,
dependencies install karega, server start karega aur browser khol dega.

Manual:

```bat
cd pdf-unlock
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe app.py
```

Phir kholein: <http://127.0.0.1:5000>

## Use

1. PDF upload karein (max 50 MB).
2. Range set karein — default `000000 → 111111` hai. Poori 6-digit range ke liye
   **"Poori 6-digit range"** chip dabayein (`000000 → 999999`).
3. CPU workers select karein (default = aapke CPU cores).
4. **Brute Force Start** dabayein. Progress, speed aur ETA screen par dikhte hain.
5. Password milte hi **Unlocked PDF Download** ka link active ho jata hai.
   Roke kar range badal kar dobara try bhi kar sakte hain.

## Standalone EXE (embedded Python)

Agar aapko Python install kiye bagair chalana hai:

```bat
build_exe.bat
```

Output: `dist\PDF-Unlock.exe` — chalanе par browser automatically khul jayega.

## Test

Server chal ho to:

```bat
.venv\Scripts\python.exe smoke_test.py
```

`test_locked.pdf` ek sample file hai jiska password `010101` hai (range ke andar).
Test UI, upload, found / not-found, unencrypted PDF, cancel aur download ko check karta hai.

## Notes

- Server sirf `127.0.0.1` par sunta hai — network par accessible nahi.
- Upload aur output files 2 ghante baad automatically delete ho jate hain.
- Slow ho to workers badhayein; 111,112 passwords typical desktop par ~1 minute me check hote hain.
