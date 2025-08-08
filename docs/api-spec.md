# Reflect AI - API仕様書

## ベースURL
```
https://reflect-ai-backend-[region]-[project-id].a.run.app
```

## 認証
すべてのAPIエンドポイントはFirebase Authentication JWTトークンによる認証が必要です。

```
Authorization: Bearer <firebase-jwt-token>
```

## エンドポイント一覧

### 1. POST /journals
暗号化されたジャーナルエントリを保存

#### リクエスト
```json
{
  "encrypted_content": "U2FsdGVkX1+vupppZksvRf5pq5g5XjFRIipRkwB0K1Y96Qsv2Lm+31cmzaAILwyt...",
  "encrypted_dek": "CiQA4hKSKg4...",
  "iv": "MTIzNDU2Nzg5MDEyMzQ1Ng==",
  "content_hash": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
  "metadata": {
    "word_count": 150,
    "mood_score": 0.3,
    "tags": ["仕事", "ストレス"],
    "device_info": {
      "platform": "iOS",
      "app_version": "1.0.0"
    }
  }
}
```

#### レスポンス
```json
{
  "success": true,
  "journal_id": "journal_20240115_103000_abc123",
  "created_at": "2024-01-15T10:30:00Z"
}
```

### 2. POST /query
AI分析クエリの実行

#### リクエスト
```json
{
  "query": "最近、何にイライラしてるかな？",
  "analysis_type": "pattern_analysis",
  "date_range": {
    "start": "2024-01-01T00:00:00Z",
    "end": "2024-01-15T23:59:59Z"
  },
  "max_entries": 50
}
```

#### レスポンス
```json
{
  "success": true,
  "analysis": {
    "insights": [
      {
        "pattern": "「会議」という言葉が含まれる日に、ストレス関連の表現が多く見られます",
        "confidence": 0.85,
        "frequency": 7
      }
    ],
    "suggestions": [
      "会議に関する感情について、もう少し詳しく振り返ってみませんか？",
      "このパターンについて、あなた自身はどのように感じますか？"
    ],
    "emotional_trends": {
      "overall_mood": 0.2,
      "trend": "stable",
      "key_emotions": [
        {
          "emotion": "不安",
          "frequency": 5
        }
      ]
    }
  },
  "processed_entries": 15,
  "cache_used": false,
  "processing_time_ms": 2340
}
```

### 3. GET /journals
ユーザーのジャーナル一覧取得（メタデータのみ）

#### クエリパラメータ
- `limit`: 取得件数（デフォルト: 20, 最大: 100）
- `offset`: オフセット
- `start_date`: 開始日（ISO 8601形式）
- `end_date`: 終了日（ISO 8601形式）

#### レスポンス
```json
{
  "success": true,
  "journals": [
    {
      "journal_id": "journal_20240115_103000_abc123",
      "metadata": {
        "created_at": "2024-01-15T10:30:00Z",
        "word_count": 150,
        "mood_score": 0.3,
        "tags": ["仕事", "ストレス"]
      }
    }
  ],
  "total_count": 45,
  "has_more": true
}
```

### 4. DELETE /journals/{journal_id}
特定のジャーナルエントリを削除

#### レスポンス
```json
{
  "success": true,
  "message": "Journal entry deleted successfully"
}
```

## エラーレスポンス

### 認証エラー (401)
```json
{
  "success": false,
  "error": "UNAUTHORIZED",
  "message": "Invalid or expired authentication token"
}
```

### 暗号化エラー (400)
```json
{
  "success": false,
  "error": "ENCRYPTION_FAILED",
  "message": "Failed to decrypt journal content"
}
```

### レート制限エラー (429)
```json
{
  "success": false,
  "error": "RATE_LIMIT_EXCEEDED",
  "message": "Too many requests. Please try again later.",
  "retry_after": 60
}
```
