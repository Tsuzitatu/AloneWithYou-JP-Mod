# Alone With You 日本語化Mod (Unofficial Japanese Localization Mod)

PC版 **Alone With You**（Epic Games Store 版で全編クリア検証済み）向けの非公式日本語化Modです。

このリポジトリには翻訳データとビルド／パッチ適用スクリプトのみを収録しており、**ゲームの原作バイナリ・画像・音声・英文テキストは一切含まれていません**。

---

## 主な特徴

- **全編日本語対応（5,284箇所）**: 本編ストーリー、探索コメント、選択肢、ポーズ／オプションメニュー、確認ダイアログ、アイテムラベルを日本語化
- **高精細日本語フォント再構築**: 6種類のゲーム内フォント（`FONT[5, 8, 12, 15, 18, 21]`）を `Noto Sans JP` で GM-QOI（`2048x2048`）テクスチャとして再構築（文字欠落ゼロ・黒枠なし）
- **日本語向け禁則改行＆動的連結幅チェック**: 行頭禁則（句読点・閉じ括弧・小書き仮名・リーダー等）や変数連結時の文字はみ出しを全件自動検証
- **謎解き配慮**: 英語入力が必要なパスワード（`THIS JOB SUCKS`, `RABBITS`, `FILTER` 等）について、単数・複数ニュアンスや原語ヒントを自然な形で補足
- **安全な自動バックアップ＆復元**: 初回適用時に元の `data.win` を `data.win.pre-jp-bak` として自動保存し、いつでもバニラ英語版へ復元可能

---

## 対象バージョン

- **動作確認済み**: PC版 *Alone With You*（Epic Games Store 版）
  - 対象バニラ `data.win` サイズ: `80,748,310` bytes
  - 対象バニラ `data.win` SHA-256: `86b9cf50882634fe03b6675892e1bf5d36611875ca306e43681272d601353769`
  - 日本語化後 `data.win` サイズ: `84,893,558` bytes
  - 日本語化後 `data.win` SHA-256: `28b30299e0159f244a8be0c01b1c05905b3a94e2e21fe02baba28df5584069f4`
- ※ Steam 版など他ストア／別バージョンの `data.win` は未検証です（ハッシュが異なる場合は安全のため自動停止します）。

---

## 導入方法

### 方法1：Release版ZIPで簡単導入（おすすめ・追加ライブラリ不要）

必要な環境：**Python 3**（標準ライブラリのみ使用、`Pillow` 不要）

1. 本リポジトリの [Releases](https://github.com/Tsuzitatu/AloneWithYou-JP-Mod/releases/latest) から `AloneWithYou_JP_Mod_v1.0.0.zip` をダウンロードして展開します。
2. **`install_jp_mod.bat`** をダブルクリックします。
   - デフォルト以外の場所にインストールしている場合は、ゲームフォルダを `install_jp_mod.bat` にドラッグ＆ドロップするか、コマンドプロンプトで以下を実行します：
     ```bat
     python apply_jp_mod.py "D:\Games\AloneWithYou"
     ```
3. 自動的に `data.win.pre-jp-bak` が作成され、日本語化された `data.win` が適用されます。

### 方法2：このリポジトリのソースから直接ビルドして適用

必要な環境：**Python 3**、`Pillow`（`pip install pillow`）、および `NotoSansJP-VF.ttf`（Windows標準または Google Fonts）

```bat
pip install pillow
python scripts\build_jp_mod.py --game-dir "C:\Program Files\Epic Games\AloneWithYou"
```

翻訳テキスト（`translations/translations.json`）を編集した後に再折り返し・再ビルド・構造検証を行う場合：

```bat
python scripts\wrap_and_audit.py --vanilla "C:\Program Files\Epic Games\AloneWithYou\data.win.pre-jp-bak"
python scripts\build_jp_mod.py --game-dir "C:\Program Files\Epic Games\AloneWithYou"
python scripts\verify_final_mod.py --game-dir "C:\Program Files\Epic Games\AloneWithYou"
```

---

## バニラ（英語版）への復元方法

- **`restore_vanilla.bat`** をダブルクリックするか、以下を実行してください：
  ```bat
  python scripts\restore_vanilla.py "C:\Program Files\Epic Games\AloneWithYou"
  ```
- バックアップ（`data.win.pre-jp-bak`）の SHA-256 を検証した上で `data.win` を元に戻します。

---

## リポジトリ構成

```text
├── translations/
│   ├── translations.json          # 日本語翻訳元データ（5,284件）
│   └── translations_wrapped.json  # 禁則・文字幅計算済みデータ
├── scripts/
│   ├── apply_jp_mod.py            # Release用差分パッチ (.awypatch) 適用スクリプト
│   ├── restore_vanilla.py         # バニラ復元スクリプト
│   ├── build_jp_mod.py            # ソースから data.win を直接生成するビルダー
│   ├── build_bytecode_patcher.py  # GMLバイトコード（文字列処理・表示枠）パッチ処理
│   ├── wrap_and_audit.py          # フォント幅計測・禁則改行・連結幅監査ツール
│   ├── verify_final_mod.py        # 構築後 data.win の構造・QOI・グリフ完全性検証ツール
│   ├── qoi_codec.py               # GameMaker QOI/BZ2 テクスチャ検証デコーダ
│   └── create_patch.py            # 純粋差分パッチ (.awypatch) ＆ Release ZIP 生成ツール
├── install_jp_mod.bat
├── restore_vanilla.bat
├── LICENSE
└── README.md
```

---

## ライセンス・免責事項

- 本リポジトリのスクリプトおよびツール類は [MIT License](LICENSE) で公開しています。
- **Alone With You** は © BancyCo / Benjamin Rivers Inc. の著作物です。本プロジェクトは非公式のファンメイド日本語化Modであり、開発元・販売元とは一切関係ありません。
- 原作の著作物（ゲーム本体バイナリ、画像、音声、英文スクリプト等）は本リポジトリおよび配布パッチに含まれません。権利者様からの公開停止要請があった場合は速やかに対応いたします。
- フォント生成には [Noto Sans JP](https://fonts.google.com/noto/specimen/Noto+Sans+JP)（SIL Open Font License 1.1）を使用しています。
