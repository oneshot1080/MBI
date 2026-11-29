//! Constant-time verification of the `Authorization: Bearer <invoke_secret>` header.

/// Compare two byte strings without short-circuiting on the first mismatch.
fn constant_time_eq(left: &[u8], right: &[u8]) -> bool {
    if left.len() != right.len() {
        return false;
    }
    let mut diff: u8 = 0;
    for (a, b) in left.iter().zip(right.iter()) {
        diff |= a ^ b;
    }
    diff == 0
}

/// Verify a raw `Authorization` header against the expected invoke secret.
///
/// Mirrors Python's `_verify_request_auth`: the `Bearer ` prefix is required and
/// the comparison is constant time. An empty expected secret never verifies.
pub fn verify_bearer(header: Option<&str>, expected: &str) -> bool {
    if expected.is_empty() {
        return false;
    }
    let Some(value) = header else {
        return false;
    };
    let Some(token) = value.strip_prefix("Bearer ") else {
        return false;
    };
    constant_time_eq(token.trim().as_bytes(), expected.as_bytes())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn accepts_matching_bearer_token() {
        assert!(verify_bearer(Some("Bearer s3cret"), "s3cret"));
        assert!(verify_bearer(Some("Bearer  s3cret "), "s3cret"));
    }

    #[test]
    fn rejects_missing_prefix_wrong_token_or_empty_secret() {
        assert!(!verify_bearer(None, "s3cret"));
        assert!(!verify_bearer(Some("s3cret"), "s3cret"));
        assert!(!verify_bearer(Some("Basic s3cret"), "s3cret"));
        assert!(!verify_bearer(Some("Bearer other"), "s3cret"));
        assert!(!verify_bearer(Some("Bearer "), "s3cret"));
        assert!(!verify_bearer(Some("Bearer "), ""));
    }

    #[test]
    fn constant_time_eq_handles_length_mismatch() {
        assert!(constant_time_eq(b"abc", b"abc"));
        assert!(!constant_time_eq(b"abc", b"abcd"));
        assert!(!constant_time_eq(b"abc", b"abd"));
    }
}
