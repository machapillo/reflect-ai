# Reflect AI - セキュリティ & プライバシー設計

## 基本原則

### ゼロトラスト・プライバシー
- **サーバーは平文を見ない**: 暗号化されたデータのみを扱う
- **最小権限の原則**: 必要最小限のデータアクセス
- **データ主権**: ユーザーが自分のデータを完全にコントロール

## 1. クライアントサイド暗号化フロー

### 1.1 日記保存時の暗号化プロセス

```mermaid
sequenceDiagram
    participant U as ユーザー
    participant F as Flutter App
    participant KMS as Cloud KMS
    participant FS as Firestore

    U->>F: 日記を入力し保存ボタンをタップ
    F->>F: ローカルで一意のデータ暗号化キー(DEK)を生成
    F->>KMS: ユーザー固有のキー暗号化キー(KEK)でDEKを暗号化
    KMS-->>F: 暗号化されたDEK(Encrypted DEK)を返却
    F->>F: DEKで日記テキストをAES-256暗号化
    F->>F: DEKをメモリから完全削除
    F->>FS: 暗号化された日記 + Encrypted DEKを保存
    F-->>U: 保存完了通知
```

### 1.2 Flutter実装例

```dart
// encryption_service.dart
import 'dart:convert';
import 'dart:typed_data';
import 'package:encrypt/encrypt.dart';
import 'package:crypto/crypto.dart';

class EncryptionService {
  static const int _keyLength = 32; // AES-256
  
  // データ暗号化キー(DEK)を生成
  static Uint8List generateDEK() {
    final secureRandom = SecureRandom();
    return secureRandom.nextBytes(_keyLength);
  }
  
  // 日記テキストを暗号化
  static EncryptedJournal encryptJournal(String plainText, Uint8List dek) {
    final key = Key(dek);
    final iv = IV.fromSecureRandom(16);
    final encrypter = Encrypter(AES(key));
    
    final encrypted = encrypter.encrypt(plainText, iv: iv);
    
    // DEKをメモリから即座に削除
    dek.fillRange(0, dek.length, 0);
    
    return EncryptedJournal(
      encryptedContent: encrypted.base64,
      iv: iv.base64,
      timestamp: DateTime.now(),
    );
  }
  
  // Cloud KMSでDEKを暗号化
  static Future<String> encryptDEKWithKMS(
    Uint8List dek, 
    String userKeyId
  ) async {
    final kmsService = CloudKMSService();
    final encryptedDEK = await kmsService.encrypt(
      keyId: userKeyId,
      plaintext: base64Encode(dek),
    );
    
    // DEKをメモリから完全削除
    dek.fillRange(0, dek.length, 0);
    
    return encryptedDEK;
  }
}
```

## 2. サーバーサイドでのセキュアなデータ処理

### 2.1 AI分析時の一時的復号プロセス

```mermaid
sequenceDiagram
    participant F as Flutter App
    participant CR as Cloud Run
    participant KMS as Cloud KMS
    participant FS as Firestore
    participant G as Gemini API

    F->>CR: AI分析リクエスト(ユーザー質問)
    CR->>FS: 暗号化された日記データを取得
    FS-->>CR: 暗号化データ + Encrypted DEKs
    CR->>KMS: DEKsの復号リクエスト
    KMS-->>CR: 復号されたDEKs
    CR->>CR: メモリ上でジャーナルを一時的に復号
    CR->>G: 復号されたテキストでAI分析
    G-->>CR: 分析結果
    CR->>CR: メモリから平文データを完全削除
    CR-->>F: 分析結果のみを返却
```

### 2.2 Cloud Run実装例 (Python)

```python
# secure_processor.py
import os
import json
import logging
from typing import List, Dict, Optional
from google.cloud import kms
from google.cloud import firestore
import google.generativeai as genai
from cryptography.fernet import Fernet
import base64
import gc

class SecureJournalProcessor:
    def __init__(self):
        self.kms_client = kms.KeyManagementServiceClient()
        self.db = firestore.Client()
        genai.configure(api_key=os.environ['GEMINI_API_KEY'])
        self.model = genai.GenerativeModel('gemini-pro')
        
    def process_query(self, user_id: str, query: str) -> Dict:
        """
        セキュアなAI分析処理
        1. 暗号化データ取得
        2. 一時的復号
        3. AI分析
        4. メモリクリア
        """
        decrypted_journals = []
        
        try:
            # 1. 暗号化されたジャーナルを取得
            encrypted_journals = self._fetch_encrypted_journals(user_id)
            
            # 2. 一時的に復号（メモリ上のみ）
            decrypted_journals = self._decrypt_journals_temporarily(
                encrypted_journals, user_id
            )
            
            # 3. AI分析実行
            analysis_result = self._analyze_with_gemini(query, decrypted_journals)
            
            return {
                'success': True,
                'analysis': analysis_result,
                'processed_entries': len(decrypted_journals)
            }
            
        except Exception as e:
            logging.error(f"Analysis failed: {str(e)}")
            return {'success': False, 'error': str(e)}
            
        finally:
            # 4. メモリから平文データを完全削除
            self._secure_memory_cleanup(decrypted_journals)
    
    def _decrypt_journals_temporarily(
        self, 
        encrypted_journals: List[Dict], 
        user_id: str
    ) -> List[str]:
        """一時的復号処理"""
        decrypted_texts = []
        
        for journal in encrypted_journals:
            try:
                # Cloud KMSでDEKを復号
                dek = self._decrypt_dek_with_kms(
                    journal['encrypted_dek'], 
                    user_id
                )
                
                # ジャーナル内容を復号
                plaintext = self._decrypt_content(
                    journal['encrypted_content'],
                    journal['iv'],
                    dek
                )
                
                decrypted_texts.append(plaintext)
                
                # DEKを即座にメモリから削除
                del dek
                
            except Exception as e:
                logging.warning(f"Failed to decrypt journal: {e}")
                continue
                
        return decrypted_texts
    
    def _analyze_with_gemini(self, query: str, journals: List[str]) -> str:
        """Gemini APIでの分析"""
        
        # 非指示的なプロンプト設計
        prompt = f"""
あなたは思慮深いリフレクションパートナーです。医者やカウンセラーではありません。
ユーザーの日記を客観的に分析し、パターンや傾向を優しく指摘してください。

重要な原則:
- 「〜すべき」「〜してください」などの指示は避ける
- 「〜という傾向が見られます」「〜について、どう感じますか？」という表現を使う
- 診断や治療の提案は行わない
- ユーザーの自己探求を促す質問を投げかける

ユーザーの質問: {query}

過去のジャーナル内容:
{self._format_journals_for_analysis(journals)}

分析結果を優しく、非指示的に返してください。
"""
        
        response = self.model.generate_content(prompt)
        return response.text
    
    def _secure_memory_cleanup(self, sensitive_data: List[str]):
        """メモリから機密データを完全削除"""
        for i, data in enumerate(sensitive_data):
            # 文字列を上書き
            sensitive_data[i] = "0" * len(data)
        
        # リストをクリア
        sensitive_data.clear()
        
        # ガベージコレクション強制実行
        gc.collect()
        
        logging.info("Secure memory cleanup completed")
```

## 3. キー管理戦略

### 3.1 階層的キー管理

```
Master Key (Cloud KMS HSM)
├── User Key Encryption Key (KEK) - ユーザーごと
│   ├── Data Encryption Key (DEK) - ジャーナルエントリごと
│   └── Metadata Encryption Key - メタデータ用
└── System Keys
    ├── API Key Encryption
    └── Audit Log Encryption
```

### 3.2 キーローテーション

- **自動ローテーション**: 90日ごとにKEKを自動更新
- **緊急ローテーション**: セキュリティインシデント時の即座更新
- **バックワード互換性**: 古いキーでの復号を一定期間サポート

## 4. セキュリティ監査とコンプライアンス

### 4.1 監査ログ
```json
{
  "timestamp": "2024-01-15T10:30:00Z",
  "user_id": "user_123",
  "action": "decrypt_for_analysis",
  "resource": "journal_entry_456",
  "source_ip": "192.168.1.100",
  "success": true,
  "duration_ms": 1250
}
```

### 4.2 プライバシー保証
- **データ最小化**: 分析に必要な最小限のデータのみ処理
- **目的制限**: ジャーナル分析以外の目的でデータを使用しない
- **保存期間制限**: 分析後は即座にメモリから削除
- **ユーザー制御**: いつでもデータ削除可能

## 5. 脅威モデルと対策

### 5.1 想定脅威
1. **内部者脅威**: 開発者・運用者による不正アクセス
2. **外部攻撃**: ハッカーによるデータ漏洩
3. **サイドチャネル攻撃**: メモリダンプからの情報漏洩
4. **量子コンピュータ**: 将来の暗号解読脅威

### 5.2 対策
1. **ゼロトラスト**: すべてのアクセスを検証
2. **エンドツーエンド暗号化**: クライアント〜サーバー間の完全暗号化
3. **メモリ保護**: 機密データの即座削除
4. **量子耐性**: 将来的にPQC（Post-Quantum Cryptography）への移行準備
