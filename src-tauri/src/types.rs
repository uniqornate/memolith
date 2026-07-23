use std::collections::HashMap;

use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SidecarStatus {
    pub running: bool,
    pub warm: bool,
    pub drawer_count: Option<u64>,
    pub mempalace_version: Option<String>,
    pub required_mempalace_version: Option<String>,
    pub compatible: bool,
    pub error: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct WingTree {
    pub total: u64,
    pub wings: HashMap<String, HashMap<String, u64>>,
}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct SearchFilters {
    #[serde(default)]
    pub wing: Option<String>,
    #[serde(default)]
    pub room: Option<String>,
    #[serde(default)]
    pub source_file: Option<String>,
    #[serde(default)]
    pub n_results: Option<u32>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SearchResult {
    pub text: String,
    pub wing: String,
    pub room: String,
    pub source_file: String,
    pub source_path: String,
    pub created_at: String,
    #[serde(default)]
    pub authored_at: Option<String>,
    pub similarity: Option<f64>,
    pub distance: Option<f64>,
    #[serde(default)]
    pub effective_distance: Option<f64>,
    #[serde(default)]
    pub closet_boost: Option<f64>,
    #[serde(default)]
    pub matched_via: Option<String>,
    #[serde(default)]
    pub closet_preview: Option<String>,
    #[serde(default)]
    pub bm25_score: Option<f64>,
    #[serde(default)]
    pub ide: Option<String>,
    #[serde(default)]
    pub provider: Option<String>,
    #[serde(default)]
    pub model: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SearchResponse {
    pub query: String,
    pub results: Vec<SearchResult>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct GraphNode {
    pub id: String,
    pub label: String,
    pub size: f64,
    pub kind: String,
    #[serde(default)]
    pub meta: serde_json::Value,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct GraphEdge {
    pub source: String,
    pub target: String,
    pub weight: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct GraphData {
    pub nodes: Vec<GraphNode>,
    pub edges: Vec<GraphEdge>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DateRange {
    pub first: Option<String>,
    pub last: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UsageStats {
    pub sessions: u64,
    pub messages: u64,
    pub total_tokens: u64,
    pub active_days: u64,
    pub current_streak: u64,
    pub longest_streak: u64,
    pub peak_hour: Option<u8>,
    pub favorite_model: Option<String>,
    pub heatmap: HashMap<String, u64>,
    pub date_range: DateRange,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ConversationMessage {
    pub role: String,
    pub text: String,
    pub timestamp: Option<String>,
    pub model: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Conversation {
    pub source_path: String,
    pub kind: String,
    pub messages: Vec<ConversationMessage>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ConversationPreview {
    pub source_path: String,
    pub kind: String,
    pub messages: Vec<ConversationMessage>,
    pub message_count: usize,
}

#[cfg(test)]
mod tests {
    use super::SearchResponse;

    #[test]
    fn lexical_search_accepts_null_vector_scores() {
        let response = serde_json::json!({
            "query": "PolyMono",
            "results": [{
                "text": "# PolyMono",
                "wing": "sessions",
                "room": "technical",
                "source_file": "conversation.jsonl",
                "source_path": "C:\\archive\\conversation.jsonl",
                "created_at": "2026-07-23T00:00:00",
                "similarity": null,
                "distance": null,
                "matched_via": "bm25_sqlite",
                "bm25_score": 0.42
            }]
        });

        let parsed: SearchResponse = serde_json::from_value(response).expect("lexical response should deserialize");
        assert_eq!(parsed.results.len(), 1);
        assert!(parsed.results[0].similarity.is_none());
        assert!(parsed.results[0].distance.is_none());
    }
}
