// Temporary check of the two acceptance scenarios. It is never committed.
use pest_meta::ast::{Expr, Rule, RuleType};
use pest_meta::optimizer::{optimize, OptimizedExpr};

fn choice(letters: &[&str]) -> OptimizedExpr {
    let mut parts = letters.iter().map(|s| Expr::Str(s.to_string()));
    let first = parts.next().unwrap();
    let expr = parts.fold(first, |a, b| Expr::Choice(Box::new(a), Box::new(b)));
    let rule = Rule { name: "rule".to_owned(), ty: RuleType::Normal, expr };
    optimize(vec![rule]).remove(0).expr
}

#[test]
fn single_literal_is_unchanged() {
    assert_eq!(choice(&["x"]), OptimizedExpr::Str("x".to_owned()));
}

#[test]
fn a_b_c_becomes_one_range() {
    assert_eq!(choice(&["a", "b", "c"]), OptimizedExpr::Range("a".to_owned(), "c".to_owned()));
}

#[test]
fn repeated_a_becomes_one_letter() {
    assert_eq!(choice(&["a", "a", "a"]), OptimizedExpr::Str("a".to_owned()));
}
