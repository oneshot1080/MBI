//! Bounded replay cache for `Idempotency-Key`, mirroring the Python SDK's LRU.

use std::collections::{HashMap, VecDeque};

/// Cached response body plus status, replayed for a repeated idempotency key.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CachedResponse {
    pub status: u16,
    pub body: String,
}

#[derive(Debug)]
pub struct IdempotencyCache {
    capacity: usize,
    entries: HashMap<String, CachedResponse>,
    order: VecDeque<String>,
}

impl IdempotencyCache {
    pub fn new(capacity: usize) -> Self {
        Self {
            capacity: capacity.max(1),
            entries: HashMap::new(),
            order: VecDeque::new(),
        }
    }

    /// Return a cached response and refresh its recency.
    pub fn get(&mut self, key: &str) -> Option<CachedResponse> {
        let cached = self.entries.get(key).cloned()?;
        self.touch(key);
        Some(cached)
    }

    /// Store a response, evicting the least recently used entry when full.
    pub fn put(&mut self, key: &str, status: u16, body: String) {
        if key.is_empty() {
            return;
        }
        self.entries
            .insert(key.to_string(), CachedResponse { status, body });
        self.touch(key);
        while self.entries.len() > self.capacity {
            if let Some(oldest) = self.order.pop_front() {
                self.entries.remove(&oldest);
            } else {
                break;
            }
        }
    }

    pub fn len(&self) -> usize {
        self.entries.len()
    }

    pub fn is_empty(&self) -> bool {
        self.entries.is_empty()
    }

    fn touch(&mut self, key: &str) {
        self.order.retain(|existing| existing != key);
        self.order.push_back(key.to_string());
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn replays_a_stored_response() {
        let mut cache = IdempotencyCache::new(4);
        assert!(cache.get("k").is_none());
        cache.put("k", 200, "{}".to_string());
        assert_eq!(
            cache.get("k"),
            Some(CachedResponse {
                status: 200,
                body: "{}".to_string()
            })
        );
    }

    #[test]
    fn evicts_least_recently_used_entry() {
        let mut cache = IdempotencyCache::new(2);
        cache.put("a", 200, "a".to_string());
        cache.put("b", 200, "b".to_string());
        assert!(cache.get("a").is_some());
        cache.put("c", 200, "c".to_string());
        assert!(cache.get("b").is_none(), "b was the least recently used");
        assert_eq!(cache.len(), 2);
    }

    #[test]
    fn empty_key_is_ignored() {
        let mut cache = IdempotencyCache::new(2);
        cache.put("", 200, "{}".to_string());
        assert!(cache.is_empty());
    }
}
