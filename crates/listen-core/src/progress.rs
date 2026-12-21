//! Where each game's ladder was left, so the next visit carries on there
//! instead of at the easiest rung (spec §2.2). Kept apart from the adult
//! settings: it changes as the child plays, not when a grown-up chooses.

use crate::calib::Tune;
use crate::games::ALL;

/// A rung, and the band it was reached in.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct Left {
    lo: u8,
    hi: u8,
    level: u8,
}

/// The last rung of each game, in [`ALL`] order.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Progress(Vec<Option<Left>>);

impl Default for Progress {
    fn default() -> Self {
        Progress(vec![None; ALL.len()])
    }
}

impl Progress {
    /// The rung a visit to game `i` starts on. A band the grown-up has
    /// changed since starts at its own beginning.
    pub fn start(&self, i: usize, tune: &Tune) -> u8 {
        match self.0[i] {
            Some(p) if (p.lo, p.hi) == (tune.lo, tune.hi) => p.level,
            _ => tune.lo,
        }
    }

    /// Remember that game `i` is on `level`; true if that is news.
    pub fn note(&mut self, i: usize, tune: &Tune, level: u8) -> bool {
        if self.start(i, tune) == level {
            return false;
        }
        self.0[i] = Some(Left {
            lo: tune.lo,
            hi: tune.hi,
            level,
        });
        true
    }

    /// `slug=lo,hi,level` lines, for games that have moved.
    pub fn encode(&self) -> String {
        ALL.iter()
            .zip(&self.0)
            .filter_map(|(g, p)| p.map(|p| format!("{}={},{},{}\n", g.slug(), p.lo, p.hi, p.level)))
            .collect()
    }

    /// Unreadable lines are skipped: that game starts at the beginning.
    pub fn decode(text: &str) -> Progress {
        let mut out = Progress::default();
        for line in text.lines() {
            let Some((slug, v)) = line.split_once('=') else {
                continue;
            };
            let Some(i) = ALL.iter().position(|g| g.slug() == slug) else {
                continue;
            };
            let n: Vec<u8> = v.split(',').filter_map(|x| x.parse().ok()).collect();
            if let [lo, hi, level] = n[..] {
                if (lo..=hi).contains(&level) {
                    out.0[i] = Some(Left { lo, hi, level });
                }
            }
        }
        out
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::calib::{preset, Age};
    use crate::games::by_slug;

    #[test]
    fn a_game_resumes_where_it_was_left_and_others_do_not_move() {
        let (i, _) = by_slug("twins").unwrap();
        let (other, _) = by_slug("loud").unwrap();
        let tune = preset(Age::Five, "twins");
        let mut p = Progress::default();
        assert_eq!(p.start(i, &tune), tune.lo);
        assert!(!p.note(i, &tune, tune.lo), "nothing new to save");
        assert!(p.note(i, &tune, tune.lo + 2));
        assert!(!p.note(i, &tune, tune.lo + 2));
        let mut p = Progress::decode(&p.encode());
        assert_eq!(p.start(i, &tune), tune.lo + 2);
        let loud = preset(Age::Five, "loud");
        assert_eq!(p.start(other, &loud), loud.lo);
        assert!(p.note(i, &tune, tune.lo), "stepping back is remembered too");
        assert_eq!(Progress::decode(&p.encode()).start(i, &tune), tune.lo);
    }

    #[test]
    fn a_band_the_grown_up_changed_starts_at_its_beginning() {
        let (i, _) = by_slug("twins").unwrap();
        let mut p = Progress::default();
        let five = preset(Age::Five, "twins");
        p.note(i, &five, five.hi);
        let four = preset(Age::Four, "twins");
        assert_eq!(p.start(i, &four), four.lo);
        let narrower = Tune {
            hi: five.hi - 1,
            ..five
        };
        assert_eq!(p.start(i, &narrower), five.lo);
    }

    #[test]
    fn unreadable_progress_is_ignored() {
        for text in [
            "",
            "???",
            "nope=0,1,1",
            "twins=0,2",
            "twins=0,2,3",
            "twins=a,b,c",
        ] {
            assert_eq!(Progress::decode(text), Progress::default(), "{text}");
        }
    }
}
