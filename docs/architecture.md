# Reflect AI - システムアーキテクチャ

## 全体システム構成

### アーキテクチャ図 (Mermaid.js)

```mermaid
graph TB
    subgraph "クライアント層"
        A[Flutter App]
        A1[暗号化ライブラリ]
        A2[UI Components]
        A3[State Management]
    end

    subgraph "Google Cloud Platform"
        subgraph "セキュリティ層"
            B[Cloud KMS]
            B1[暗号化キー管理]
            B2[キーローテーション]
        end

        subgraph "API層"
            C[Cloud Run]
            C1[認証・認可]
            C2[暗号化/復号処理]
            C3[AI分析エンジン]
        end

        subgraph "AI層"
            D[Gemini API]
            D1[自然言語処理]
            D2[パターン分析]
            D3[非指示的応答生成]
        end

        subgraph "データ層"
            E[Firebase Firestore]
            E1[暗号化されたジャーナル]
            E2[ユーザーメタデータ]
            E3[分析結果キャッシュ]
        end
    end

    A --> A1
    A1 --> B
    A --> C
    C --> B
    C --> D
    C --> E
    B --> C2
    D --> C3
    E --> C2

    classDef client fill:#e1f5fe
    classDef security fill:#fff3e0
    classDef api fill:#f3e5f5
    classDef ai fill:#e8f5e8
    classDef data fill:#fce4ec

    class A,A1,A2,A3 client
    class B,B1,B2 security
    class C,C1,C2,C3 api
    class D,D1,D2,D3 ai
    class E,E1,E2,E3 data
```

## 技術選定理由

### フロントエンド: Flutter
- **クロスプラットフォーム対応**: iOS/Android両対応でハッカソンでのデモに最適
- **豊富な暗号化ライブラリ**: `encrypt`、`crypto`パッケージによるクライアントサイド暗号化
- **高性能UI**: 滑らかなアニメーションでユーザー体験を向上
- **状態管理**: Riverpod/Blocによる堅牢な状態管理

### バックエンド: Cloud Run
- **サーバーレス**: 自動スケーリングでコスト効率が良い
- **セキュリティ**: VPCネイティブでプライベートネットワーク構成可能
- **高速起動**: コールドスタート時間が短く、リアルタイム分析に適している
- **コンテナベース**: Dockerによる一貫した開発・本番環境

### データベース: Firebase Firestore
- **NoSQL**: 柔軟なスキーマでジャーナルデータの多様性に対応
- **リアルタイム同期**: オフライン対応とリアルタイム更新
- **セキュリティルール**: きめ細かいアクセス制御
- **スケーラビリティ**: 自動スケーリングで成長に対応

### AI: Gemini API
- **多言語対応**: 日本語の自然言語処理に優れている
- **コンテキスト理解**: 長文の日記内容を適切に理解・分析
- **安全性**: Google AI Principlesに基づく責任あるAI
- **統合性**: Google Cloudとのネイティブ統合

### セキュリティ: Cloud KMS
- **ハードウェアセキュリティ**: HSM（Hardware Security Module）による鍵保護
- **キー管理**: 自動ローテーション、バックアップ、監査ログ
- **コンプライアンス**: FIPS 140-2 Level 3認証
- **統合**: Google Cloudサービスとの緊密な統合

## データフロー

### 1. ジャーナル保存フロー
```
ユーザー入力 → Flutter暗号化 → Cloud KMS鍵取得 → 暗号化実行 → Firestore保存
```

### 2. AI分析フロー
```
ユーザー質問 → Cloud Run → Firestore暗号化データ取得 → Cloud KMS復号 → Gemini API分析 → 結果返却 → メモリクリア
```

### 3. セキュリティ保証
- **暗号化データのみ保存**: 平文データはサーバーに保存されない
- **一時的復号**: 分析時のみメモリ上で復号、処理後即座に破棄
- **ゼロトラスト**: すべての通信を暗号化、認証・認可を徹底

## 非機能要件

### パフォーマンス
- **応答時間**: AI分析結果を3秒以内に返却
- **同時接続**: 1,000ユーザーの同時利用をサポート
- **データ転送**: 暗号化オーバーヘッドを最小化

### 可用性
- **稼働率**: 99.9%の可用性を目標
- **障害復旧**: 自動フェイルオーバーとバックアップ
- **監視**: Cloud Monitoringによる24/7監視

### セキュリティ
- **暗号化**: AES-256による強固な暗号化
- **認証**: Firebase Authenticationによる多要素認証
- **監査**: すべてのアクセスをCloud Audit Logsで記録
