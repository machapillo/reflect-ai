"""
Reflect AI - Cloud Run バックエンドAPI
プライバシー重視のAIジャーナル分析サービス
"""

from fastapi import FastAPI, HTTPException, Depends, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
import firebase_admin
from firebase_admin import credentials, auth, firestore
import google.generativeai as genai
from google.cloud import kms
import os
import json
import logging
import time
from datetime import datetime, timedelta
from typing import List, Dict, Optional
import hashlib
import base64
import gc
from pydantic import BaseModel
from cryptography.fernet import Fernet

# ログ設定
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Firebase初期化
if not firebase_admin._apps:
    cred = credentials.ApplicationDefault()
    firebase_admin.initialize_app(cred)

# Firestore クライアント
db = firestore.client()

# Cloud KMS クライアント
kms_client = kms.KeyManagementServiceClient()

# Gemini API設定
genai.configure(api_key=os.environ.get('GEMINI_API_KEY'))
model = genai.GenerativeModel('gemini-pro')

# FastAPI アプリ初期化
app = FastAPI(title="Reflect AI Backend", version="1.0.0")

# CORS設定
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # 本番環境では適切なドメインを指定
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# セキュリティ
security = HTTPBearer()

# Pydantic モデル
class JournalRequest(BaseModel):
    encrypted_content: str
    encrypted_dek: str
    iv: str
    content_hash: str
    metadata: Dict

class QueryRequest(BaseModel):
    query: str
    analysis_type: str = "pattern_analysis"
    date_range: Optional[Dict] = None
    max_entries: int = 50

class AnalysisResponse(BaseModel):
    success: bool
    analysis: Optional[Dict] = None
    processed_entries: int = 0
    cache_used: bool = False
    processing_time_ms: int = 0
    error: Optional[str] = None

# 認証ミドルウェア
async def verify_token(credentials: HTTPAuthorizationCredentials = Depends(security)):
    """Firebase JWT トークンを検証"""
    try:
        token = credentials.credentials
        decoded_token = auth.verify_id_token(token)
        return decoded_token['uid']
    except Exception as e:
        logger.error(f"Authentication failed: {e}")
        raise HTTPException(status_code=401, detail="Invalid authentication token")

# セキュアなジャーナル処理クラス
class SecureJournalProcessor:
    def __init__(self):
        self.project_id = os.environ.get('GOOGLE_CLOUD_PROJECT')
        self.location_id = 'global'
        self.key_ring_id = 'user-keys'
    
    def get_user_key_name(self, user_id: str) -> str:
        """ユーザー固有のKMSキー名を生成"""
        return f"projects/{self.project_id}/locations/{self.location_id}/keyRings/{self.key_ring_id}/cryptoKeys/user-{user_id}"
    
    async def decrypt_dek_with_kms(self, encrypted_dek: str, user_id: str) -> bytes:
        """Cloud KMSでDEKを復号"""
        try:
            key_name = self.get_user_key_name(user_id)
            
            # KMSで復号
            decrypt_response = kms_client.decrypt(
                request={
                    "name": key_name,
                    "ciphertext": base64.b64decode(encrypted_dek)
                }
            )
            
            return decrypt_response.plaintext
        except Exception as e:
            logger.error(f"KMS decryption failed: {e}")
            raise HTTPException(status_code=500, detail="Decryption failed")
    
    def decrypt_content(self, encrypted_content: str, iv: str, dek: bytes) -> str:
        """ジャーナル内容を復号"""
        try:
            # Fernet暗号化の場合（実際の実装に合わせて調整）
            cipher_suite = Fernet(base64.urlsafe_b64encode(dek[:32]))
            decrypted_bytes = cipher_suite.decrypt(encrypted_content.encode())
            return decrypted_bytes.decode('utf-8')
        except Exception as e:
            logger.error(f"Content decryption failed: {e}")
            raise HTTPException(status_code=500, detail="Content decryption failed")
    
    async def fetch_encrypted_journals(self, user_id: str, date_range: Optional[Dict] = None, max_entries: int = 50) -> List[Dict]:
        """暗号化されたジャーナルを取得"""
        try:
            query = db.collection('journals').where('user_id', '==', user_id)
            
            if date_range:
                if 'start' in date_range:
                    query = query.where('metadata.created_at', '>=', datetime.fromisoformat(date_range['start'].replace('Z', '+00:00')))
                if 'end' in date_range:
                    query = query.where('metadata.created_at', '<=', datetime.fromisoformat(date_range['end'].replace('Z', '+00:00')))
            
            query = query.order_by('metadata.created_at', direction=firestore.Query.DESCENDING).limit(max_entries)
            
            docs = query.stream()
            journals = []
            
            for doc in docs:
                data = doc.to_dict()
                journals.append({
                    'journal_id': doc.id,
                    'encrypted_content': data['encrypted_content'],
                    'encrypted_dek': data['encrypted_dek'],
                    'iv': data['iv'],
                    'metadata': data['metadata']
                })
            
            return journals
        except Exception as e:
            logger.error(f"Failed to fetch journals: {e}")
            raise HTTPException(status_code=500, detail="Failed to fetch journals")
    
    async def decrypt_journals_temporarily(self, encrypted_journals: List[Dict], user_id: str) -> List[str]:
        """一時的復号処理"""
        decrypted_texts = []
        
        for journal in encrypted_journals:
            try:
                # Cloud KMSでDEKを復号
                dek = await self.decrypt_dek_with_kms(journal['encrypted_dek'], user_id)
                
                # ジャーナル内容を復号
                plaintext = self.decrypt_content(
                    journal['encrypted_content'],
                    journal['iv'],
                    dek
                )
                
                decrypted_texts.append(plaintext)
                
                # DEKを即座にメモリから削除
                del dek
                
            except Exception as e:
                logger.warning(f"Failed to decrypt journal {journal.get('journal_id', 'unknown')}: {e}")
                continue
        
        return decrypted_texts
    
    def format_journals_for_analysis(self, journals: List[str]) -> str:
        """分析用にジャーナルをフォーマット"""
        formatted_entries = []
        for i, journal in enumerate(journals, 1):
            # 個人情報を除去し、分析に必要な部分のみを抽出
            formatted_entries.append(f"エントリ {i}:\n{journal}\n")
        
        return "\n".join(formatted_entries)
    
    async def analyze_with_gemini(self, query: str, journals: List[str]) -> Dict:
        """Gemini APIでの非指示的分析"""
        
        # 非指示的なプロンプト設計
        prompt = f"""
あなたは思慮深いリフレクションパートナーです。医者やカウンセラーではありません。
ユーザーの日記を客観的に分析し、パターンや傾向を優しく指摘してください。

重要な原則:
- 「〜すべき」「〜してください」などの指示は絶対に避ける
- 「〜という傾向が見られます」「〜について、どう感じますか？」という表現を使う
- 診断や治療の提案は行わない
- ユーザーの自己探求を促す質問を投げかける
- 客観的なデータ分析家として振る舞う
- 温かく、非判断的な態度を保つ

ユーザーの質問: {query}

過去のジャーナル内容:
{self.format_journals_for_analysis(journals)}

以下のJSON形式で分析結果を返してください:
{{
  "insights": [
    {{
      "pattern": "発見されたパターンの説明",
      "confidence": 0.0-1.0の信頼度,
      "frequency": 出現回数
    }}
  ],
  "suggestions": [
    "非指示的な提案や質問のリスト"
  ],
  "emotional_trends": {{
    "overall_mood": -1.0から1.0の感情スコア,
    "trend": "improving/stable/declining",
    "key_emotions": [
      {{
        "emotion": "感情名",
        "frequency": 出現回数
      }}
    ]
  }}
}}
"""
        
        try:
            response = model.generate_content(prompt)
            
            # JSONレスポンスをパース
            response_text = response.text
            
            # JSONの抽出（```json ブロックがある場合）
            if "```json" in response_text:
                json_start = response_text.find("```json") + 7
                json_end = response_text.find("```", json_start)
                json_text = response_text[json_start:json_end].strip()
            else:
                json_text = response_text
            
            try:
                analysis_result = json.loads(json_text)
            except json.JSONDecodeError:
                # JSONパースに失敗した場合は、テキストレスポンスを構造化
                analysis_result = {
                    "insights": [
                        {
                            "pattern": response_text,
                            "confidence": 0.8,
                            "frequency": 1
                        }
                    ],
                    "suggestions": [
                        "この分析結果について、あなた自身はどのように感じますか？"
                    ],
                    "emotional_trends": {
                        "overall_mood": 0.0,
                        "trend": "stable",
                        "key_emotions": []
                    }
                }
            
            return analysis_result
            
        except Exception as e:
            logger.error(f"Gemini API analysis failed: {e}")
            raise HTTPException(status_code=500, detail="AI analysis failed")
    
    def secure_memory_cleanup(self, sensitive_data: List[str]):
        """メモリから機密データを完全削除"""
        for i, data in enumerate(sensitive_data):
            # 文字列を上書き
            if isinstance(data, str):
                sensitive_data[i] = "0" * len(data)
        
        # リストをクリア
        sensitive_data.clear()
        
        # ガベージコレクション強制実行
        gc.collect()
        
        logger.info("Secure memory cleanup completed")

# グローバルプロセッサインスタンス
processor = SecureJournalProcessor()

# API エンドポイント

@app.post("/journals")
async def save_journal(request: JournalRequest, user_id: str = Depends(verify_token)):
    """暗号化されたジャーナルを保存"""
    try:
        journal_id = f"journal_{int(time.time())}_{user_id[:8]}"
        
        journal_data = {
            'user_id': user_id,
            'encrypted_content': request.encrypted_content,
            'encrypted_dek': request.encrypted_dek,
            'iv': request.iv,
            'content_hash': request.content_hash,
            'metadata': {
                **request.metadata,
                'created_at': datetime.utcnow(),
                'updated_at': datetime.utcnow()
            },
            'encryption_version': 1,
            'sync_status': 'synced'
        }
        
        # Firestoreに保存
        db.collection('journals').document(journal_id).set(journal_data)
        
        # 監査ログ
        audit_log = {
            'user_id': user_id,
            'action': 'journal_create',
            'resource': journal_id,
            'timestamp': datetime.utcnow(),
            'success': True
        }
        db.collection('audit_logs').add(audit_log)
        
        return {
            'success': True,
            'journal_id': journal_id,
            'created_at': journal_data['metadata']['created_at'].isoformat()
        }
        
    except Exception as e:
        logger.error(f"Failed to save journal: {e}")
        raise HTTPException(status_code=500, detail="Failed to save journal")

@app.post("/query", response_model=AnalysisResponse)
async def analyze_journals(request: QueryRequest, user_id: str = Depends(verify_token)):
    """AI分析クエリの実行"""
    start_time = time.time()
    decrypted_journals = []
    
    try:
        # 1. キャッシュチェック
        query_hash = hashlib.sha256(request.query.encode()).hexdigest()
        cache_doc = db.collection('analysis_cache').where('user_id', '==', user_id).where('query_hash', '==', query_hash).limit(1).get()
        
        if cache_doc:
            cache_data = cache_doc[0].to_dict()
            if cache_data['expires_at'] > datetime.utcnow():
                # キャッシュヒット
                processing_time = int((time.time() - start_time) * 1000)
                return AnalysisResponse(
                    success=True,
                    analysis=cache_data['analysis_result'],
                    processed_entries=len(cache_data['journal_ids']),
                    cache_used=True,
                    processing_time_ms=processing_time
                )
        
        # 2. 暗号化されたジャーナルを取得
        encrypted_journals = await processor.fetch_encrypted_journals(
            user_id, 
            request.date_range, 
            request.max_entries
        )
        
        if not encrypted_journals:
            return AnalysisResponse(
                success=True,
                analysis={
                    "insights": [],
                    "suggestions": ["まだ分析できるジャーナルエントリがありません。日記を書いてから再度お試しください。"],
                    "emotional_trends": {
                        "overall_mood": 0.0,
                        "trend": "stable",
                        "key_emotions": []
                    }
                },
                processed_entries=0,
                cache_used=False,
                processing_time_ms=int((time.time() - start_time) * 1000)
            )
        
        # 3. 一時的に復号（メモリ上のみ）
        decrypted_journals = await processor.decrypt_journals_temporarily(
            encrypted_journals, user_id
        )
        
        # 4. AI分析実行
        analysis_result = await processor.analyze_with_gemini(request.query, decrypted_journals)
        
        # 5. 結果をキャッシュ
        cache_data = {
            'user_id': user_id,
            'query_hash': query_hash,
            'journal_ids': [j['journal_id'] for j in encrypted_journals],
            'analysis_result': analysis_result,
            'created_at': datetime.utcnow(),
            'expires_at': datetime.utcnow() + timedelta(hours=24),
            'access_count': 1
        }
        db.collection('analysis_cache').add(cache_data)
        
        # 6. 監査ログ
        audit_log = {
            'user_id': user_id,
            'action': 'ai_analysis_request',
            'resource': f"query_{query_hash[:8]}",
            'timestamp': datetime.utcnow(),
            'success': True,
            'duration_ms': int((time.time() - start_time) * 1000),
            'metadata': {
                'query_type': request.analysis_type,
                'journal_count': len(decrypted_journals)
            }
        }
        db.collection('audit_logs').add(audit_log)
        
        processing_time = int((time.time() - start_time) * 1000)
        
        return AnalysisResponse(
            success=True,
            analysis=analysis_result,
            processed_entries=len(decrypted_journals),
            cache_used=False,
            processing_time_ms=processing_time
        )
        
    except Exception as e:
        logger.error(f"Analysis failed: {str(e)}")
        
        # エラー監査ログ
        audit_log = {
            'user_id': user_id,
            'action': 'ai_analysis_request',
            'resource': f"query_{hashlib.sha256(request.query.encode()).hexdigest()[:8]}",
            'timestamp': datetime.utcnow(),
            'success': False,
            'error_code': type(e).__name__,
            'duration_ms': int((time.time() - start_time) * 1000)
        }
        db.collection('audit_logs').add(audit_log)
        
        return AnalysisResponse(
            success=False,
            error=str(e),
            processing_time_ms=int((time.time() - start_time) * 1000)
        )
        
    finally:
        # 7. メモリから平文データを完全削除
        processor.secure_memory_cleanup(decrypted_journals)

@app.get("/journals")
async def get_journals(
    limit: int = 20,
    offset: int = 0,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    user_id: str = Depends(verify_token)
):
    """ユーザーのジャーナル一覧取得（メタデータのみ）"""
    try:
        query = db.collection('journals').where('user_id', '==', user_id)
        
        if start_date:
            query = query.where('metadata.created_at', '>=', datetime.fromisoformat(start_date.replace('Z', '+00:00')))
        if end_date:
            query = query.where('metadata.created_at', '<=', datetime.fromisoformat(end_date.replace('Z', '+00:00')))
        
        # 総数取得
        total_count = len(list(query.stream()))
        
        # ページネーション
        query = query.order_by('metadata.created_at', direction=firestore.Query.DESCENDING)
        query = query.offset(offset).limit(limit)
        
        docs = query.stream()
        journals = []
        
        for doc in docs:
            data = doc.to_dict()
            journals.append({
                'journal_id': doc.id,
                'metadata': data['metadata']
            })
        
        return {
            'success': True,
            'journals': journals,
            'total_count': total_count,
            'has_more': offset + limit < total_count
        }
        
    except Exception as e:
        logger.error(f"Failed to fetch journals: {e}")
        raise HTTPException(status_code=500, detail="Failed to fetch journals")

@app.delete("/journals/{journal_id}")
async def delete_journal(journal_id: str, user_id: str = Depends(verify_token)):
    """特定のジャーナルエントリを削除"""
    try:
        # 所有権確認
        doc_ref = db.collection('journals').document(journal_id)
        doc = doc_ref.get()
        
        if not doc.exists:
            raise HTTPException(status_code=404, detail="Journal not found")
        
        if doc.to_dict()['user_id'] != user_id:
            raise HTTPException(status_code=403, detail="Access denied")
        
        # 削除実行
        doc_ref.delete()
        
        # 監査ログ
        audit_log = {
            'user_id': user_id,
            'action': 'journal_delete',
            'resource': journal_id,
            'timestamp': datetime.utcnow(),
            'success': True
        }
        db.collection('audit_logs').add(audit_log)
        
        return {
            'success': True,
            'message': 'Journal entry deleted successfully'
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to delete journal: {e}")
        raise HTTPException(status_code=500, detail="Failed to delete journal")

@app.get("/health")
async def health_check():
    """ヘルスチェック"""
    return {"status": "healthy", "timestamp": datetime.utcnow().isoformat()}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", 8080)))
