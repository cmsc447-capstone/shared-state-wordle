alter table word drop constraint word_word_check;
alter table word add constraint word_word_check
    check (word ~ '^[a-zAEIOUN]{5}$');
