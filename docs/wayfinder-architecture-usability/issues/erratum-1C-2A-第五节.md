# 勘误：1-C + 2-A 评论第五节

本图 #1 评论 [1-C + 2-A](https://github.com/MC-freshman/ai-architecture-usability-map/issues/1#issuecomment-7610149045) 第五节原句「保留不动：T4 §5 的 6 项枚举与硬停/只读表」有误。

按该评论第二节裁定，`reason` 枚举应扩至 8 项（+`probe_failed` +`render_failed`）；「保留不动」仅指硬停/只读表的结构，不是指 6 项枚举不变。

扩枚举与主码语义扩展已写入 T4 票（#5）的回填评论。