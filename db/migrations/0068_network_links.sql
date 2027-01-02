-- Task 069: the 14 connections of the Mirrant diagram ("Copy 3 of SLD 2"), verified by the project team.
-- Kept by place name because several places (pump houses, City OHTs) are not registered sites. No routes are stored.
create table wg.network_link (
    from_name   text not null,
    to_name     text not null,
    anchor_site text not null default 'Balappakona GLBR',  -- visible to whoever can see this site
    reference   text not null default 'Mirrant diagram Copy 3 of SLD 2; verified by the project team',
    primary key (from_name, to_name)
);
insert into wg.network_link (from_name, to_name) values
 ('Balappakona GLBR', 'Yadiki PH'),
 ('Balappakona GLBR', 'Pedda Ekkaluru PH'),
 ('Balappakona GLBR', 'RWS&S Office PH'),
 ('Balappakona GLBR', 'Yerraguntapalli PH'),
 ('Yadiki PH', 'Yadiki 40KL GLBR'),
 ('Yadiki PH', 'Yadiki GLSR'),
 ('Pedda Ekkaluru PH', 'Turkapalli GLBR'),
 ('RWS&S Office PH', 'City OHTs'),
 ('Yerraguntapalli PH', 'A. Kondapuram GLBR'),
 ('Turkapalli GLBR', 'Kottakonda PH'),
 ('Kottakonda PH', 'Kottakonda GLBR'),
 ('Kottakonda GLBR', 'Pedda Vaduguru PH'),
 ('Pedda Vaduguru PH', 'G. Venkatampalli GLBR'),
 ('Pedda Vaduguru PH', 'Lakshmipalli GLBR')
on conflict do nothing;
